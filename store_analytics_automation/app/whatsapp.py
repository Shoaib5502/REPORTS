import os,requests
from app.config import WHATSAPP_MODE,BAILEYS_URL,META_ACCESS_TOKEN,META_PHONE_NUMBER_ID
def send_store_pdf(store_id,group_id,pdf_path):
    if not group_id: raise ValueError(f"No destination mapped for {store_id}")
    if WHATSAPP_MODE=="disabled":
        print(f"[disabled] Store {store_id} -> mapped destination {group_id}: {pdf_path}"); return
    if WHATSAPP_MODE=="baileys":
        with open(pdf_path,"rb") as f:
            r=requests.post(f"{BAILEYS_URL}/send-document",data={"jid":group_id,"caption":f"Store {store_id} daily report"},
                            files={"file":(os.path.basename(pdf_path),f,"application/pdf")},timeout=90)
        r.raise_for_status(); return
    if WHATSAPP_MODE=="cloud":
        raise RuntimeError("Cloud API group delivery is not supported by this adapter; use approved 1:1 delivery.")
    raise ValueError("Unknown WHATSAPP_MODE")
