-- 初始字典：费用区分、费用池、常见写法。取自 2026 年 10 月表格，之后可在页面上修改。
-- 执行方式：psql -d allocation -v ON_ERROR_STOP=1 -f 002_seed.sql

BEGIN;

INSERT INTO expense_class (name, handling, sort_order) VALUES
    ('集体费用',     'pool',        10),
    ('后端人员费用', 'person',      20),
    ('项目费用',     'project',     30),
    ('人事费用',     'pool',        40),
    ('客服费用',     'defer',       50),
    ('万达',         'record_only', 60),
    ('老板',         'none',        70);

INSERT INTO cost_pool (name, source_type, sort_order) VALUES
    ('租金',               'items',      10),
    ('管理费',             'items',      20),
    ('水费',               'items',      30),
    ('电费',               'items',      40),
    ('宽带费',             'broadband',  50),
    ('猫猫费用',           'items',      60),
    ('办公用品及日常支出', 'items',      70),
    ('清洁用品',           'items',      80),
    ('兼职阿姨费用',       'items',      90),
    ('陶姐费用',           'items',     100),
    ('周叔费用',           'items',     110),
    ('行政前台费用',       'items',     120),
    ('黄淑华费用',         'items',     130),
    ('林美吟费用',         'items',     140),
    ('欧婉贤费用',         'items',     150),
    ('罗瑜费用',           'items',     160),
    ('boss账号',           'items',     170),
    ('其他费用（AI）',     'items',     180);

INSERT INTO alias (alias, cost_pool_id)
SELECT a.alias, p.id
FROM (VALUES
    ('猫猫们的费用',                             '猫猫费用'),
    ('前台',                                     '行政前台费用'),
    ('黄淑华',                                   '黄淑华费用'),
    ('林美吟',                                   '林美吟费用'),
    ('欧婉贤',                                   '欧婉贤费用'),
    ('罗瑜',                                     '罗瑜费用'),
    ('AI系统，除李总/豪总/mc/安美，其余项目分摊', '其他费用（AI）')
) AS a (alias, pool_name)
JOIN cost_pool p ON p.name = a.pool_name;

COMMIT;
