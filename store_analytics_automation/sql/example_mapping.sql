-- Example WhatsApp mappings. Replace demo JIDs with real group ids obtained
-- from the WhatsApp bridge (POST /groups/create) or your provider.
-- store_id = 'HQ' is the company-report destination; it never receives
-- store-level data and stores never receive the company report.
INSERT INTO store_whatsapp_map (store_id, whatsapp_group_id, group_name)
VALUES
  ('S001', '120000000000000000@g.us', 'Store S001 - Daily Reports'),
  ('HQ',   '120000000000000001@g.us', 'HQ - Company Reports')
ON CONFLICT (store_id) DO UPDATE
  SET whatsapp_group_id = EXCLUDED.whatsapp_group_id,
      group_name        = EXCLUDED.group_name;
-- MySQL equivalent: INSERT ... ON DUPLICATE KEY UPDATE
--   whatsapp_group_id = VALUES(whatsapp_group_id), group_name = VALUES(group_name);
