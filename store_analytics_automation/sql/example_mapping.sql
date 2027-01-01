-- Replace demo JID with a verified destination from your approved bridge.
INSERT INTO store_whatsapp_map(store_id,whatsapp_group_id)
VALUES ('S001','120000000000000000@g.us')
ON CONFLICT(store_id) DO UPDATE SET whatsapp_group_id=EXCLUDED.whatsapp_group_id;
