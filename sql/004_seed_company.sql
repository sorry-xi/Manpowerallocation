-- 004_seed_company.sql
-- 公司主体与代付主体别名：依据「乾宇收款应付账单」里出现的代付主体建立。
-- 幂等：已存在则跳过。

INSERT INTO company (name, remark) VALUES
    ('网狐',            '广州网狐网络科技有限公司，办公楼402代付'),
    ('百丝道',          '办公楼405代付'),
    ('通美汇',          '办公楼403代付'),
    ('星盘',            '办公楼406代付 / 客服服务费预付'),
    ('熵增',            '零星代付（快递等）'),
    ('曜野',            '5栋204-207代付'),
    ('乾宇',            '乾宇本部'),
    ('HEYI（儿童品牌）', '儿童品牌主体'),
    ('ALAK(ALAK品牌)',  'ALAK品牌主体')
ON CONFLICT (name) DO NOTHING;

-- 代付表/钉钉流水里的不同写法 -> 公司主体（导入时模糊匹配兜底）
INSERT INTO alias (alias, company_id)
SELECT a.alias, c.id
FROM (VALUES
    ('HEYI',               'HEYI（儿童品牌）'),
    ('儿童品牌',            'HEYI（儿童品牌）'),
    ('HEYI（儿童品牌）',    'HEYI（儿童品牌）'),
    ('ALAK',               'ALAK(ALAK品牌)'),
    ('ALAK品牌',            'ALAK(ALAK品牌)'),
    ('ALAK(ALAK品牌)',      'ALAK(ALAK品牌)'),
    ('网狐网络',            '网狐'),
    ('广州网狐网络科技有限公司', '网狐'),
    ('熵增代付',            '熵增'),
    ('星盘代付',            '星盘')
) AS a (alias, company_name)
JOIN company c ON c.name = a.company_name
ON CONFLICT (alias) WHERE company_id IS NOT NULL DO NOTHING;
