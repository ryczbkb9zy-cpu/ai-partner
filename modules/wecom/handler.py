"""
企业微信消息回调模块：接收用户消息 → AI 伙伴处理 → 回复
"""
import hashlib
import base64
import struct
import time
import logging
import xml.etree.ElementTree as ET
from Crypto.Cipher import AES
from fastapi import APIRouter, Request, Query, HTTPException
from modules.config import config
from modules.memory.sessions import get_current_session, save_turn, get_recent_context

logger = logging.getLogger("wecom")
router = APIRouter(prefix="/wecom", tags=["wecom"])

CORP_ID = config.get("wecom", {}).get("corp_id", "")
TOKEN = config.get("wecom", {}).get("token", "ai_partner_token")
ENCODING_AES_KEY = config.get("wecom", {}).get("encoding_aes_key", "")
AGENT_ID = config.get("wecom", {}).get("agent_id", "")


def _aes_decrypt(encrypted: str) -> str:
    """AES 解密企业微信消息"""
    key = base64.b64decode(ENCODING_AES_KEY + "=")
    cipher = AES.new(key, AES.MODE_CBC, key[:16])
    plain = cipher.decrypt(base64.b64decode(encrypted))
    # PKCS7 去填充
    pad = plain[-1]
    plain = plain[:-pad]
    # 解析：前16字节随机数 + 4字节长度 + 消息 + CorpID
    content_len = struct.unpack("!I", plain[16:20])[0]
    content = plain[20:20 + content_len].decode("utf-8")
    return content


def _aes_encrypt(msg: str) -> str:
    """AES 加密回复消息"""
    key = base64.b64decode(ENCODING_AES_KEY + "=")
    # 随机16字节 + 4字节长度 + 消息 + CorpID
    import os
    raw = os.urandom(16) + struct.pack("!I", len(msg.encode("utf-8"))) + msg.encode("utf-8") + CORP_ID.encode("utf-8")
    # PKCS7 填充
    pad = 32 - len(raw) % 32
    raw += bytes([pad] * pad)
    cipher = AES.new(key, AES.MODE_CBC, key[:16])
    return base64.b64encode(cipher.encrypt(raw)).decode()


def _signature(timestamp: str, nonce: str, echostr: str = "") -> str:
    """生成企业微信签名"""
    arr = sorted([TOKEN, timestamp, nonce, echostr])
    return hashlib.sha1("".join(arr).encode()).hexdigest()


def _parse_msg(xml_str: str) -> dict:
    """解析企业微信 XML 消息"""
    root = ET.fromstring(xml_str)
    return {child.tag: child.text for child in root}


@router.get("/callback")
async def verify_url(
    msg_signature: str = Query(...),
    timestamp: str = Query(...),
    nonce: str = Query(...),
    echostr: str = Query(...),
):
    """企业微信 URL 验证"""
    sig = _signature(timestamp, nonce, echostr)
    if sig != msg_signature:
        raise HTTPException(status_code=403, detail="签名验证失败")
    decrypted = _aes_decrypt(echostr)
    return decrypted  # 必须返回原始字符串，不能转 int


@router.post("/callback")
async def receive_message(
    request: Request,
    msg_signature: str = Query(...),
    timestamp: str = Query(...),
    nonce: str = Query(...),
):
    """接收企业微信消息"""
    import httpx

    body = await request.body()
    xml_str = body.decode("utf-8")
    logger.info(f"收到企业微信消息: {xml_str[:200]}")

    # 解析加密消息
    try:
        msg_data = _parse_msg(xml_str)
        encrypted = msg_data.get("Encrypt", "")
        decrypted = _aes_decrypt(encrypted)
        msg = _parse_msg(decrypted)
    except Exception as e:
        logger.error(f"消息解密失败: {e}")
        return "success"

    msg_type = msg.get("MsgType", "")
    from_user = msg.get("FromUserName", "")
    content = msg.get("Content", "").strip()

    if msg_type != "text" or not content:
        return "success"

    logger.info(f"用户 {from_user}: {content}")

    # 调用 AI 伙伴处理（走本地 API）
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                "http://127.0.0.1:8642/v1/chat/completions",
                json={
                    "model": "deepseek-v4-pro",
                    "messages": [{"role": "user", "content": content}],
                    "temperature": 0.7,
                    "max_tokens": 1024
                }
            )
            resp.raise_for_status()
            ai_reply = resp.json()["choices"][0]["message"]["content"]
    except Exception as e:
        logger.error(f"AI 调用失败: {e}")
        ai_reply = "抱歉，AI 伙伴暂时无法响应。"

    # 构造回复 XML
    now = int(time.time())
    reply_xml = f"""<xml>
<ToUserName><![CDATA[{from_user}]]></ToUserName>
<FromUserName><![CDATA[{AGENT_ID}]]></FromUserName>
<CreateTime>{now}</CreateTime>
<MsgType><![CDATA[text]]></MsgType>
<Content><![CDATA[{ai_reply}]]></Content>
</xml>"""

    # 加密回复
    encrypted_reply = _aes_encrypt(reply_xml)
    sig = _signature(str(now), nonce, encrypted_reply)
    reply_xml_enc = f"""<xml>
<Encrypt><![CDATA[{encrypted_reply}]]></Encrypt>
<MsgSignature><![CDATA[{sig}]]></MsgSignature>
<TimeStamp>{now}</TimeStamp>
<Nonce><![CDATA[{nonce}]]></Nonce>
</xml>"""

    from fastapi.responses import Response
    return Response(content=reply_xml_enc, media_type="application/xml")
