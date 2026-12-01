-- 005_recurring_monthly.sql
-- 固定摊销：部分来源（如「每月固定支出」表）只给每月金额，不给总额与期数，
-- 因此显式保存 monthly_amount；为空时仍按 总额 / 期数 计算。

ALTER TABLE recurring_template
    ADD COLUMN IF NOT EXISTS monthly_amount numeric(14, 6);

COMMENT ON COLUMN recurring_template.monthly_amount IS
    '每月摊销金额；为空时按 total_amount / months 计算';
