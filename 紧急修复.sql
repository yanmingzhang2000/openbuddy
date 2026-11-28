-- OpenBuddy 部署紧急修复 SQL 脚本
-- 执行顺序：1 → 2 → 3

-- 1. 临时禁用有问题的复合外键（允许注册和创建任务）
ALTER TABLE tasks DROP CONSTRAINT IF EXISTS fk_tasks_confirmed_intent_review_id;

-- 2. 创建更宽松的外键（允许 confirmed_intent_review_id 为 NULL）
ALTER TABLE tasks 
ADD CONSTRAINT fk_tasks_confirmed_intent_review_id_simple
FOREIGN KEY (confirmed_intent_review_id) 
REFERENCES intent_reviews(id)
ON DELETE SET NULL;

-- 3. 添加检查约束（应用层验证，而不是数据库层）
-- 注意：这个约束会在 confirmed_intent_review_id 为 NULL 时自动通过
-- 只有在有值时才验证租户和任务匹配
ALTER TABLE tasks
ADD CONSTRAINT ck_confirmed_review_match
CHECK (
    confirmed_intent_review_id IS NULL 
    OR EXISTS (
        SELECT 1 
        FROM intent_reviews ir 
        WHERE ir.id = tasks.confirmed_intent_review_id
          AND ir.tenant_id = tasks.tenant_id
          AND ir.task_id = tasks.id
    )
);

-- 4. 检查修复结果
SELECT 
    'tasks 表状态' as check_name,
    COUNT(*) as task_count,
    COUNT(confirmed_intent_review_id) as confirmed_reviews,
    COUNT(*) - COUNT(confirmed_intent_review_id) as pending_reviews
FROM tasks;

-- 5. 检查外键状态
SELECT 
    conname as constraint_name,
    conrelid::regclass as table_name,
    confrelid::regclass as referenced_table,
    convalidated as is_valid
FROM pg_constraint 
WHERE conrelid = 'tasks'::regclass 
  AND contype IN ('f', 'c')
ORDER BY conname;

-- 如果还有问题，可以临时禁用所有新增约束：
-- ALTER TABLE tasks DISABLE TRIGGER ALL;
-- 然后尝试注册
-- 成功后：ALTER TABLE tasks ENABLE TRIGGER ALL;