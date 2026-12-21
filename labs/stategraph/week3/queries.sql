-- Oxid 0.9.0 state database SQLite schema (see: oxid query --schema)

-- 1. Resource count by type in the current workspace.
SELECT w.name AS workspace, r.resource_type AS type, COUNT(*) AS total
FROM resources r
JOIN workspaces w ON r.workspace_id = w.id
GROUP BY w.name, r.resource_type
ORDER BY w.name, total DESC;

-- 2a. Most connected resources (schema table; in oxid 0.9.0 it stays empty
-- for local random/local_file labs, so prefer 2b and `oxid blast-radius`).
SELECT r.address, COUNT(*) AS dep_count
FROM resource_dependencies d
JOIN resources r ON r.id = d.resource_id
GROUP BY r.address
ORDER BY dep_count DESC
LIMIT 20;

-- 2b. Working proxy for this lab: how many other resources embed a resource's id.
SELECT t.address, COUNT(*) AS ref_count
FROM resources t
JOIN resources s
  ON s.id <> t.id
 AND instr(s.attributes_json, CAST(json_extract(t.attributes_json, '$.id') AS TEXT)) > 0
WHERE json_extract(t.attributes_json, '$.id') IS NOT NULL
GROUP BY t.address
ORDER BY ref_count DESC;

-- 3. Audit trail: who changed what and when (last 20 recorded resource actions).
SELECT h.address, h.action, h.captured_at, rn.operation,
       rn.actor, rn.os_user, rn.hostname, rn.reason
FROM resource_history h
LEFT JOIN runs rn ON rn.id = h.run_id
ORDER BY h.captured_at DESC
LIMIT 20;

-- 4. Inventory with status and last update.
SELECT address, resource_type, status, updated_at
FROM resources
ORDER BY address;
