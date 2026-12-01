-- 003: 版本级「入职折算」开关
-- 默认打开：本月入职/离职/调岗 = round(出勤/应出勤,2) × 占比
-- 关闭：直接取名单占比（用于与历史手工表口径对齐）

BEGIN;

ALTER TABLE period_version
    ADD COLUMN IF NOT EXISTS prorate_joiners boolean NOT NULL DEFAULT true;

COMMENT ON COLUMN period_version.prorate_joiners IS
    '是否对入离职/调岗人员按出勤折算人头；关闭时全部按占比直取';

COMMIT;
