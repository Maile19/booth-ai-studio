import socket
import urllib.parse
import ipaddress
import httpx
from fastapi import HTTPException

async def is_safe_url(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return False
    
    hostname = parsed.hostname
    if not hostname:
        return False
    
    try:
        # Resolve hostname to IP
        ip = socket.gethostbyname(hostname)
        ip_addr = ipaddress.ip_address(ip)
        
        # Check against private/local ranges
        if ip_addr.is_loopback or ip_addr.is_private or ip_addr.is_link_local or ip_addr.is_multicast:
            return False
        
        return True
    except Exception:
        return False

async def fetch_url(url: str):
    if not await is_safe_url(url):
        raise HTTPException(status_code=400, detail="Unsafe URL or prohibited access")
        
    async with httpx.AsyncClient() as client:
        response = await client.get(url)
        return response.content
