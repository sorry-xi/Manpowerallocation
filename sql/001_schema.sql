-- 人力分摊系统 建表脚本（PostgreSQL 15+，建议 18）
-- 执行方式：psql -d allocation -v ON_ERROR_STOP=1 -f 001_schema.sql
--
-- 约定
--   1. 无前缀的基础表可以随时修改；v_ 开头的是某个版本的快照。
--   2. 账期内的所有数据都带 version_id，并且只能引用同一版本的快照（复合外键保证）。
--   3. 版本存档后，数据库触发器拒绝对该版本数据的任何增删改。
--   4. 分类字段用 text + check，以后新增类型只改约束。

BEGIN;

-- ============================================================ 用户
CREATE TABLE app_user (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username       text        NOT NULL UNIQUE,
    display_name   text        NOT NULL,
    password_hash  text        NOT NULL,
    role           text        NOT NULL CHECK (role IN ('admin', 'editor', 'viewer')),
    is_active      boolean     NOT NULL DEFAULT true,
    created_at     timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE app_user IS '系统用户：admin 管理员 / editor 录入员 / viewer 只读';

-- ============================================================ 基础数据
CREATE TABLE company (
    id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name               text    NOT NULL UNIQUE,
    offset_project_id  bigint,                      -- 代付默认抵扣到哪个项目部
    is_active          boolean NOT NULL DEFAULT true,
    remark             text,
    extra              jsonb   NOT NULL DEFAULT '{}'
);
COMMENT ON TABLE company IS '公司主体（网狐、百丝道、星盘等）';

CREATE TABLE brand (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name       text    NOT NULL UNIQUE,
    is_active  boolean NOT NULL DEFAULT true,
    remark     text,
    extra      jsonb   NOT NULL DEFAULT '{}'
);
COMMENT ON TABLE brand IS '品牌';

CREATE TABLE project (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name        text    NOT NULL UNIQUE,
    parent_id   bigint  REFERENCES project (id),
    brand_id    bigint  REFERENCES brand (id),
    company_id  bigint  REFERENCES company (id),    -- 结算主体
    sort_order  integer NOT NULL DEFAULT 0,
    is_active   boolean NOT NULL DEFAULT true,
    remark      text,
    extra       jsonb   NOT NULL DEFAULT '{}'
);
COMMENT ON TABLE project IS '项目部（支持上下级）';

ALTER TABLE company
    ADD CONSTRAINT company_offset_project_fk FOREIGN KEY (offset_project_id) REFERENCES project (id);

CREATE TABLE person (
    id                  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name                text    NOT NULL,           -- 允许重名，用备注区分
    default_company_id  bigint  REFERENCES company (id),
    is_active           boolean NOT NULL DEFAULT true,
    remark              text,
    extra               jsonb   NOT NULL DEFAULT '{}'
);
CREATE INDEX person_name_idx ON person (name);
COMMENT ON TABLE person IS '人员';

CREATE TABLE expense_class (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name        text    NOT NULL UNIQUE,
    handling    text    NOT NULL CHECK (handling IN ('pool', 'person', 'project', 'defer', 'none', 'record_only')),
    sort_order  integer NOT NULL DEFAULT 0,
    is_active   boolean NOT NULL DEFAULT true
);
COMMENT ON TABLE expense_class IS '费用区分及处理方式';
COMMENT ON COLUMN expense_class.handling IS
    'pool 进费用池分摊 / person 记到个人 / project 记入项目部 / defer 暂存待后续分摊表 / none 不分摊 / record_only 只记录';

CREATE TABLE cost_pool (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name         text          NOT NULL UNIQUE,
    source_type  text          NOT NULL DEFAULT 'items' CHECK (source_type IN ('items', 'broadband')),
    markup       numeric(8, 4) NOT NULL DEFAULT 1.1 CHECK (markup > 0),
    sort_order   integer       NOT NULL DEFAULT 0,
    is_active    boolean       NOT NULL DEFAULT true
);
COMMENT ON TABLE cost_pool IS '费用池（分摊表中的一列）';
COMMENT ON COLUMN cost_pool.source_type IS 'items 汇总费用明细 / broadband 汇总宽带账单（避免与付款记录重复）';

CREATE TABLE alias (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    alias         text   NOT NULL CHECK (btrim(alias) <> ''),
    company_id    bigint REFERENCES company (id)   ON DELETE CASCADE,
    brand_id      bigint REFERENCES brand (id)     ON DELETE CASCADE,
    project_id    bigint REFERENCES project (id)   ON DELETE CASCADE,
    person_id     bigint REFERENCES person (id)    ON DELETE CASCADE,
    cost_pool_id  bigint REFERENCES cost_pool (id) ON DELETE CASCADE,
    CHECK (num_nonnulls(company_id, brand_id, project_id, person_id, cost_pool_id) = 1)
);
CREATE UNIQUE INDEX alias_company_uq ON alias (alias) WHERE company_id   IS NOT NULL;
CREATE UNIQUE INDEX alias_brand_uq   ON alias (alias) WHERE brand_id     IS NOT NULL;
CREATE UNIQUE INDEX alias_project_uq ON alias (alias) WHERE project_id   IS NOT NULL;
CREATE UNIQUE INDEX alias_person_uq  ON alias (alias) WHERE person_id    IS NOT NULL;
CREATE UNIQUE INDEX alias_pool_uq    ON alias (alias) WHERE cost_pool_id IS NOT NULL;
COMMENT ON TABLE alias IS '导入时的名称匹配（同一对象的不同写法）';

CREATE TABLE recurring_template (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    summary          text           NOT NULL,
    cost_pool_id     bigint         NOT NULL REFERENCES cost_pool (id),
    total_amount     numeric(14, 2) NOT NULL,
    months           integer        NOT NULL CHECK (months > 0),
    start_month      date           NOT NULL CHECK (EXTRACT(DAY FROM start_month) = 1),
    markup_included  boolean        NOT NULL DEFAULT false,
    is_active        boolean        NOT NULL DEFAULT true,
    remark           text
);
COMMENT ON TABLE recurring_template IS '固定摊销：按起始月和期数自动带入各账期，每月金额 = 总额 / 期数';
COMMENT ON COLUMN recurring_template.markup_included IS '总额是否已含加成；为 true 时计算不再乘费用池系数';

-- ============================================================ 账期与版本
CREATE TABLE period (
    id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    month  date   NOT NULL UNIQUE CHECK (EXTRACT(DAY FROM month) = 1)
);
COMMENT ON TABLE period IS '账期（月）';

CREATE TABLE period_version (
    id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    period_id          bigint        NOT NULL REFERENCES period (id),
    version_no         integer       NOT NULL CHECK (version_no > 0),
    status             text          NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'calculated', 'archived')),
    is_current         boolean       NOT NULL DEFAULT false,
    required_days      numeric(5, 2) NOT NULL CHECK (required_days > 0),
    source_version_id  bigint        REFERENCES period_version (id),
    change_reason      text,
    created_by         bigint        REFERENCES app_user (id),
    created_at         timestamptz   NOT NULL DEFAULT now(),
    calculated_at      timestamptz,
    archived_by        bigint        REFERENCES app_user (id),
    archived_at        timestamptz,
    UNIQUE (period_id, version_no),
    CHECK ((status = 'archived') = (archived_at IS NOT NULL))
);
CREATE UNIQUE INDEX period_version_editing_uq ON period_version (period_id) WHERE status <> 'archived';
CREATE UNIQUE INDEX period_version_current_uq ON period_version (period_id) WHERE is_current;
COMMENT ON TABLE period_version IS '账期版本；每个账期同时最多一个未存档版本';
COMMENT ON COLUMN period_version.required_days IS '本月应出勤天数（手工填写）';

-- ============================================================ 版本快照
CREATE TABLE v_company (
    version_id         bigint NOT NULL REFERENCES period_version (id) ON DELETE CASCADE,
    company_id         bigint NOT NULL REFERENCES company (id),
    name               text   NOT NULL,
    offset_project_id  bigint,
    PRIMARY KEY (version_id, company_id)
);

CREATE TABLE v_brand (
    version_id  bigint NOT NULL REFERENCES period_version (id) ON DELETE CASCADE,
    brand_id    bigint NOT NULL REFERENCES brand (id),
    name        text   NOT NULL,
    PRIMARY KEY (version_id, brand_id)
);

CREATE TABLE v_project (
    version_id  bigint  NOT NULL REFERENCES period_version (id) ON DELETE CASCADE,
    project_id  bigint  NOT NULL REFERENCES project (id),
    name        text    NOT NULL,
    parent_id   bigint,
    brand_id    bigint,
    company_id  bigint,
    sort_order  integer NOT NULL DEFAULT 0,
    PRIMARY KEY (version_id, project_id),
    FOREIGN KEY (version_id, parent_id)  REFERENCES v_project (version_id, project_id) DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (version_id, brand_id)   REFERENCES v_brand (version_id, brand_id),
    FOREIGN KEY (version_id, company_id) REFERENCES v_company (version_id, company_id)
);

ALTER TABLE v_company
    ADD CONSTRAINT v_company_offset_project_fk FOREIGN KEY (version_id, offset_project_id)
        REFERENCES v_project (version_id, project_id) DEFERRABLE INITIALLY DEFERRED;

CREATE TABLE v_person (
    version_id          bigint NOT NULL REFERENCES period_version (id) ON DELETE CASCADE,
    person_id           bigint NOT NULL REFERENCES person (id),
    name                text   NOT NULL,
    default_company_id  bigint,
    PRIMARY KEY (version_id, person_id),
    FOREIGN KEY (version_id, default_company_id) REFERENCES v_company (version_id, company_id)
);

CREATE TABLE v_expense_class (
    version_id  bigint NOT NULL REFERENCES period_version (id) ON DELETE CASCADE,
    class_id    bigint NOT NULL REFERENCES expense_class (id),
    name        text   NOT NULL,
    handling    text   NOT NULL CHECK (handling IN ('pool', 'person', 'project', 'defer', 'none', 'record_only')),
    PRIMARY KEY (version_id, class_id)
);

CREATE TABLE v_cost_pool (
    version_id   bigint        NOT NULL REFERENCES period_version (id) ON DELETE CASCADE,
    pool_id      bigint        NOT NULL REFERENCES cost_pool (id),
    name         text          NOT NULL,
    source_type  text          NOT NULL CHECK (source_type IN ('items', 'broadband')),
    markup       numeric(8, 4) NOT NULL CHECK (markup > 0),
    sort_order   integer       NOT NULL DEFAULT 0,
    PRIMARY KEY (version_id, pool_id)
);

CREATE TABLE v_pool_exclusion (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    version_id  bigint NOT NULL REFERENCES period_version (id) ON DELETE CASCADE,
    pool_id     bigint NOT NULL,
    project_id  bigint,
    person_id   bigint,
    reason      text,
    CHECK (num_nonnulls(project_id, person_id) = 1),
    UNIQUE NULLS NOT DISTINCT (version_id, pool_id, project_id, person_id),
    FOREIGN KEY (version_id, pool_id)    REFERENCES v_cost_pool (version_id, pool_id),
    FOREIGN KEY (version_id, project_id) REFERENCES v_project (version_id, project_id),
    FOREIGN KEY (version_id, person_id)  REFERENCES v_person (version_id, person_id)
);
COMMENT ON TABLE v_pool_exclusion IS '某费用池不参与分摊的项目部或人员';

-- ============================================================ 人员分配
CREATE TABLE assignment (
    id                  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    version_id          bigint        NOT NULL REFERENCES period_version (id) ON DELETE CASCADE,
    person_id           bigint        NOT NULL,
    project_id          bigint        NOT NULL,
    company_id          bigint,
    share_num           integer       NOT NULL DEFAULT 1,
    share_den           integer       NOT NULL DEFAULT 1,
    change_type         text          NOT NULL DEFAULT 'full'
                                      CHECK (change_type IN ('full', 'join', 'leave', 'join_leave', 'transfer')),
    join_date           date,
    leave_date          date,
    attendance_days     numeric(5, 2) CHECK (attendance_days >= 0),
    override_headcount  numeric(12, 8) CHECK (override_headcount >= 0),
    override_reason     text,
    calc_headcount      numeric(12, 8),
    remark              text,
    CHECK (share_den > 0 AND share_num >= 0 AND share_num <= share_den),
    CHECK (change_type = 'full' OR attendance_days IS NOT NULL),
    CHECK (override_headcount IS NULL OR btrim(coalesce(override_reason, '')) <> ''),
    UNIQUE (version_id, person_id, project_id),
    FOREIGN KEY (version_id, person_id)  REFERENCES v_person (version_id, person_id),
    FOREIGN KEY (version_id, project_id) REFERENCES v_project (version_id, project_id),
    FOREIGN KEY (version_id, company_id) REFERENCES v_company (version_id, company_id)
);
COMMENT ON TABLE assignment IS '本月人员与项目部分配';
COMMENT ON COLUMN assignment.share_num IS '项目占比分子，如 1/6 保存为 1 和 6，避免小数误差';
COMMENT ON COLUMN assignment.calc_headcount IS
    '计算程序写入：全月 = 占比；入职/离职/调岗 = round(出勤天/应出勤天, 2) × 占比；有手工值时取手工值';

-- ============================================================ 导入与费用录入
CREATE TABLE import_batch (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    version_id     bigint      NOT NULL REFERENCES period_version (id) ON DELETE CASCADE,
    template_type  text        NOT NULL,
    file_name      text        NOT NULL,
    file_sha256    char(64)    NOT NULL,
    sheet_name     text        NOT NULL DEFAULT '',
    stored_path    text        NOT NULL,
    imported_by    bigint      REFERENCES app_user (id),
    imported_at    timestamptz NOT NULL DEFAULT now(),
    UNIQUE (version_id, file_sha256, sheet_name),
    UNIQUE (version_id, id)
);
COMMENT ON TABLE import_batch IS '导入批次；原文件按指纹存盘，同一版本内同一工作表不能重复导入';

CREATE TABLE raw_row (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    version_id       bigint         NOT NULL REFERENCES period_version (id) ON DELETE CASCADE,
    batch_id         bigint         NOT NULL,
    row_no           integer        NOT NULL,
    data             jsonb          NOT NULL,
    approval_no      text,
    doc_date         date,
    project_text     text,
    description      text,
    amount           numeric(14, 2),
    approval_result  text,
    status           text           NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'classified', 'excluded')),
    exclude_reason   text,
    CHECK (status <> 'excluded' OR btrim(coalesce(exclude_reason, '')) <> ''),
    UNIQUE (batch_id, row_no),
    UNIQUE (version_id, id),
    FOREIGN KEY (version_id, batch_id) REFERENCES import_batch (version_id, id) ON DELETE CASCADE
);
CREATE INDEX raw_row_status_idx   ON raw_row (version_id, status);
CREATE INDEX raw_row_approval_idx ON raw_row (approval_no);
COMMENT ON TABLE raw_row IS '导入的原始行，先进待归类';
COMMENT ON COLUMN raw_row.data IS '原始内容；导入程序须先去掉银行账号等敏感列';

CREATE TABLE expense_item (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    version_id       bigint         NOT NULL REFERENCES period_version (id) ON DELETE CASCADE,
    raw_row_id       bigint,                        -- 一个原始行可以拆成多条明细
    recurring_id     bigint         REFERENCES recurring_template (id),
    source           text           NOT NULL CHECK (source IN
                         ('public_account', 'dingtalk', 'petty_cash', 'recurring', 'payable', 'manual')),
    paid_date        date,
    belong_month     date           CHECK (EXTRACT(DAY FROM belong_month) = 1),
    description      text           NOT NULL,
    paid_amount      numeric(14, 2),
    share_amount     numeric(18, 6) NOT NULL,
    class_id         bigint         NOT NULL,
    pool_id          bigint,
    markup_included  boolean        NOT NULL DEFAULT false,
    is_excluded      boolean        NOT NULL DEFAULT false,
    exclude_reason   text,
    approval_no      text,
    created_by       bigint         REFERENCES app_user (id),
    updated_at       timestamptz    NOT NULL DEFAULT now(),
    CHECK (NOT is_excluded OR btrim(coalesce(exclude_reason, '')) <> ''),
    UNIQUE (version_id, id),
    UNIQUE (version_id, recurring_id),
    FOREIGN KEY (version_id, raw_row_id) REFERENCES raw_row (version_id, id),
    FOREIGN KEY (version_id, class_id)   REFERENCES v_expense_class (version_id, class_id),
    FOREIGN KEY (version_id, pool_id)    REFERENCES v_cost_pool (version_id, pool_id)
);
CREATE INDEX expense_item_class_idx ON expense_item (version_id, class_id);
CREATE INDEX expense_item_pool_idx  ON expense_item (version_id, pool_id);
CREATE INDEX expense_item_raw_idx   ON expense_item (version_id, raw_row_id);
COMMENT ON TABLE expense_item IS '费用明细';
COMMENT ON COLUMN expense_item.is_excluded IS '本月不计（如上月已分摊），须填原因';

CREATE TABLE expense_target (
    id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    version_id        bigint         NOT NULL REFERENCES period_version (id) ON DELETE CASCADE,
    item_id           bigint         NOT NULL,
    person_id         bigint,
    brand_id          bigint,
    project_id        bigint,
    split_method      text           NOT NULL DEFAULT 'equal'
                                     CHECK (split_method IN ('equal', 'ratio', 'amount', 'headcount')),
    split_value       numeric(18, 6),
    allocated_amount  numeric(18, 6),
    CHECK (num_nonnulls(person_id, brand_id, project_id) = 1),
    CHECK ((split_method IN ('ratio', 'amount')) = (split_value IS NOT NULL)),
    UNIQUE NULLS NOT DISTINCT (item_id, person_id, brand_id, project_id),
    FOREIGN KEY (version_id, item_id)    REFERENCES expense_item (version_id, id) ON DELETE CASCADE,
    FOREIGN KEY (version_id, person_id)  REFERENCES v_person (version_id, person_id),
    FOREIGN KEY (version_id, brand_id)   REFERENCES v_brand (version_id, brand_id),
    FOREIGN KEY (version_id, project_id) REFERENCES v_project (version_id, project_id)
);
CREATE INDEX expense_target_item_idx ON expense_target (version_id, item_id);
COMMENT ON TABLE expense_target IS '费用对象：一条明细可多选人员、品牌、项目部';

CREATE TABLE advance_payment (
    id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    version_id         bigint         NOT NULL REFERENCES period_version (id) ON DELETE CASCADE,
    batch_id           bigint,
    company_id         bigint         NOT NULL,
    item_id            bigint,                      -- 同一笔款若还要向项目收回，关联费用明细
    description        text           NOT NULL,
    amount             numeric(14, 2) NOT NULL,     -- 可为负数
    offset_scope       text           NOT NULL DEFAULT 'office' CHECK (offset_scope IN ('office', 'service', 'none')),
    offset_project_id  bigint,                      -- 为空时用公司主体的默认抵扣项目部
    remark             text,
    UNIQUE (version_id, id),
    FOREIGN KEY (version_id, batch_id)          REFERENCES import_batch (version_id, id),
    FOREIGN KEY (version_id, company_id)        REFERENCES v_company (version_id, company_id),
    FOREIGN KEY (version_id, item_id)           REFERENCES expense_item (version_id, id),
    FOREIGN KEY (version_id, offset_project_id) REFERENCES v_project (version_id, project_id)
);
COMMENT ON TABLE advance_payment IS '代付账单';
COMMENT ON COLUMN advance_payment.offset_scope IS 'office 本表抵扣 / service 客服分摊表抵扣 / none 不抵扣';

CREATE TABLE broadband_line (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    version_id     bigint         NOT NULL REFERENCES period_version (id) ON DELETE CASCADE,
    batch_id       bigint,
    owner_name     text,
    person_id      bigint,
    main_card      text,
    amount         numeric(14, 2) NOT NULL,
    category       text,
    address        text           NOT NULL,
    pool_id        bigint,                          -- 为空表示该地址不进费用池
    is_adjustment  boolean        NOT NULL DEFAULT false,
    note           text,
    CHECK (NOT is_adjustment OR btrim(coalesce(note, '')) <> ''),
    FOREIGN KEY (version_id, batch_id)  REFERENCES import_batch (version_id, id),
    FOREIGN KEY (version_id, person_id) REFERENCES v_person (version_id, person_id),
    FOREIGN KEY (version_id, pool_id)   REFERENCES v_cost_pool (version_id, pool_id)
);
CREATE INDEX broadband_line_address_idx ON broadband_line (version_id, address);
COMMENT ON TABLE broadband_line IS '宽带账单明细，按地址汇总';

CREATE TABLE attachment (
    id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    version_id         bigint      NOT NULL REFERENCES period_version (id) ON DELETE CASCADE,
    item_id            bigint,
    advance_id         bigint,
    batch_id           bigint,
    broadband_address  text,
    file_name          text        NOT NULL,
    file_sha256        char(64)    NOT NULL,
    stored_path        text        NOT NULL,
    size_bytes         bigint      NOT NULL CHECK (size_bytes >= 0),
    uploaded_by        bigint      REFERENCES app_user (id),
    uploaded_at        timestamptz NOT NULL DEFAULT now(),
    CHECK (num_nonnulls(item_id, advance_id, batch_id, broadband_address) = 1),
    FOREIGN KEY (version_id, item_id)    REFERENCES expense_item (version_id, id)    ON DELETE CASCADE,
    FOREIGN KEY (version_id, advance_id) REFERENCES advance_payment (version_id, id) ON DELETE CASCADE,
    FOREIGN KEY (version_id, batch_id)   REFERENCES import_batch (version_id, id)    ON DELETE CASCADE
);
COMMENT ON TABLE attachment IS '附件凭证';

-- ============================================================ 计算结果
CREATE TABLE pool_result (
    version_id          bigint          NOT NULL REFERENCES period_version (id) ON DELETE CASCADE,
    pool_id             bigint          NOT NULL,
    base_amount         numeric(18, 6)  NOT NULL,   -- 加成前
    pool_amount         numeric(14, 2)  NOT NULL,   -- 加成后
    total_headcount     numeric(14, 8)  NOT NULL,
    excluded_headcount  numeric(14, 8)  NOT NULL DEFAULT 0,
    denominator         numeric(14, 8)  NOT NULL CHECK (denominator >= 0),
    PRIMARY KEY (version_id, pool_id),
    FOREIGN KEY (version_id, pool_id) REFERENCES v_cost_pool (version_id, pool_id)
);

CREATE TABLE allocation_line (
    version_id       bigint         NOT NULL REFERENCES period_version (id) ON DELETE CASCADE,
    pool_id          bigint         NOT NULL,
    project_id       bigint         NOT NULL,
    headcount        numeric(14, 8) NOT NULL,
    amount           numeric(14, 2) NOT NULL,       -- 含尾差
    rounding_adjust  numeric(14, 2) NOT NULL DEFAULT 0,
    PRIMARY KEY (version_id, pool_id, project_id),
    FOREIGN KEY (version_id, pool_id)    REFERENCES pool_result (version_id, pool_id) ON DELETE CASCADE,
    FOREIGN KEY (version_id, project_id) REFERENCES v_project (version_id, project_id)
);

CREATE TABLE settlement (
    version_id      bigint         NOT NULL REFERENCES period_version (id) ON DELETE CASCADE,
    project_id      bigint         NOT NULL,
    headcount       numeric(14, 8) NOT NULL DEFAULT 0,
    pool_amount     numeric(14, 2) NOT NULL DEFAULT 0,
    direct_amount   numeric(14, 2) NOT NULL DEFAULT 0,
    advance_offset  numeric(14, 2) NOT NULL DEFAULT 0,
    net_amount      numeric(14, 2) GENERATED ALWAYS AS (pool_amount + direct_amount - advance_offset) STORED,
    PRIMARY KEY (version_id, project_id),
    FOREIGN KEY (version_id, project_id) REFERENCES v_project (version_id, project_id)
);
COMMENT ON TABLE settlement IS '项目部结算：应付净额 = 公共分摊 + 专属费用 - 代付抵扣';

CREATE TABLE charge_summary (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    version_id  bigint         NOT NULL REFERENCES period_version (id) ON DELETE CASCADE,
    person_id   bigint,
    brand_id    bigint,
    class_id    bigint         NOT NULL,
    amount      numeric(14, 2) NOT NULL,
    CHECK (num_nonnulls(person_id, brand_id) = 1),
    UNIQUE NULLS NOT DISTINCT (version_id, person_id, brand_id, class_id),
    FOREIGN KEY (version_id, person_id) REFERENCES v_person (version_id, person_id),
    FOREIGN KEY (version_id, brand_id)  REFERENCES v_brand (version_id, brand_id),
    FOREIGN KEY (version_id, class_id)  REFERENCES v_expense_class (version_id, class_id)
);
COMMENT ON TABLE charge_summary IS '记到个人或品牌的费用汇总';

-- ============================================================ 操作日志
CREATE TABLE audit_log (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id     bigint      REFERENCES app_user (id),
    action      text        NOT NULL,
    entity      text        NOT NULL,
    entity_id   bigint,
    version_id  bigint,
    detail      jsonb       NOT NULL DEFAULT '{}',
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX audit_log_version_idx ON audit_log (version_id, created_at);

-- ============================================================ 存档只读保护
CREATE FUNCTION assert_version_editable(p_version_id bigint) RETURNS void
LANGUAGE plpgsql AS $$
DECLARE
    v_status text;
BEGIN
    -- FOR SHARE：与“存档”操作互斥，避免存档瞬间仍有数据写入
    SELECT status INTO v_status FROM period_version WHERE id = p_version_id FOR SHARE;
    IF v_status = 'archived' THEN
        RAISE EXCEPTION '版本 % 已存档，数据只读', p_version_id USING ERRCODE = '55000';
    END IF;
END $$;

CREATE FUNCTION guard_version_data() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP IN ('UPDATE', 'DELETE') THEN
        PERFORM assert_version_editable(OLD.version_id);
    END IF;
    IF TG_OP IN ('INSERT', 'UPDATE') THEN
        PERFORM assert_version_editable(NEW.version_id);
        RETURN NEW;
    END IF;
    RETURN OLD;
END $$;

DO $$
DECLARE
    t text;
BEGIN
    -- 以后新增带 version_id 的表时，重复执行同样的建触发器语句
    FOR t IN
        SELECT c.table_name
        FROM information_schema.columns c
        JOIN information_schema.tables tb USING (table_schema, table_name)
        WHERE c.table_schema = current_schema()
          AND c.column_name = 'version_id'
          AND tb.table_type = 'BASE TABLE'
          AND c.table_name <> 'audit_log'
    LOOP
        EXECUTE format(
            'CREATE TRIGGER %I BEFORE INSERT OR UPDATE OR DELETE ON %I
             FOR EACH ROW EXECUTE FUNCTION guard_version_data()',
            t || '_archive_guard', t);
    END LOOP;
END $$;

CREATE FUNCTION guard_period_version() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'draft' THEN
            RAISE EXCEPTION '新版本只能以草稿状态创建' USING ERRCODE = '55000';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.status = 'archived' THEN
        IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION '版本 % 已存档，不能删除', OLD.id USING ERRCODE = '55000';
        END IF;
        -- 存档版本只允许切换“当前生效”标记
        IF (to_jsonb(NEW) - 'is_current') <> (to_jsonb(OLD) - 'is_current') THEN
            RAISE EXCEPTION '版本 % 已存档，不能修改', OLD.id USING ERRCODE = '55000';
        END IF;
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER period_version_guard
    BEFORE INSERT OR UPDATE OR DELETE ON period_version
    FOR EACH ROW EXECUTE FUNCTION guard_period_version();

COMMIT;
