#!/usr/bin/env python3
import asyncio, aiohttp, time, random, re, json, base64, hashlib
from colorama import Fore, init
from cryptography.fernet import Fernet

init(autoreset=True)

# ================= ENCRYPTED CONFIG =================
# Base64 encoded password to hide plain text
_ENC_PASS = b'VEVBTA=='  # "TEAM" base64 encoded

def key_from_password(password: str) -> bytes:
    k = hashlib.sha256(password.encode('utf-8')).digest()
    return base64.urlsafe_b64encode(k)

def load_encrypted_config(encrypted_bytes):
    # decode base64 to get the actual password
    password = base64.b64decode(_ENC_PASS).decode('utf-8')
    key = key_from_password(password)
    f = Fernet(key)
    data = f.decrypt(encrypted_bytes)
    return json.loads(data.decode('utf-8'))

# Replace this with your actual encrypted config
ENCRYPTED_CONFIG = b'gAAAAABlY...rest_of_your_encrypted_string...'

cfg = load_encrypted_config(ENCRYPTED_CONFIG)
X_INIT_DATA_LIST = cfg.get("x_init_data", [])
API_URL = cfg.get("api_url", "")
TASK_ID_FIXED = cfg.get("task_id", 528)

# ================= SETTINGS =================
REQUESTS_PER_BATCH = 100
PAUSE_AFTER_BATCH = 5
TIMEOUT = 20
MAX_RETRIES = 3
CONCURRENCY = 30

if not X_INIT_DATA_LIST:
    raise SystemExit("No x-init-data provided. Exiting.")

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:130.0) Gecko/20100101 Firefox/130.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"
]

_balance_patterns = [
    re.compile(r'"newBalance"\s*:\s*([0-9]+)'),
    re.compile(r'"balance"\s*:\s*([0-9]+)'),
    re.compile(r'newBalance[:=]\s*([0-9]+)'),
    re.compile(r'balance[:=]\s*([0-9]+)')
]

def extract_balance(text: str):
    for p in _balance_patterns:
        m = p.search(text)
        if m:
            try: return int(m.group(1))
            except: pass
    return None

x_init_status = {x: {"active": True} for x in X_INIT_DATA_LIST}
metrics = {"success":0, "fail":0, "timeouts":0, "total":0, "balances":{}}
semaphore = asyncio.Semaphore(CONCURRENCY)

def make_headers(x_init, t):
    return {
        "Content-Type": "application/json",
        "accept": "*/*",
        "origin": "https://app.w-coin.io",
        "referer": "https://app.w-coin.io/",
        "user-agent": random.choice(USER_AGENTS),
        "x-init-data": x_init,
        "x-request-timestamp": str(t)
    }

async def send_for_x(session, x_init):
    if not x_init_status.get(x_init, {}).get("active", True):
        return None
    async with semaphore:
        await asyncio.sleep(random.uniform(0.05, 0.5))
        attempt = 0
        while attempt < MAX_RETRIES and x_init_status.get(x_init, {}).get("active", True):
            attempt += 1
            t = int(time.time())
            payload = {"taskId": TASK_ID_FIXED, "taskContents": {"viewedTimes": random.randint(1,5),"lastViewed": t-random.randint(0,30)}}
            headers = make_headers(x_init, t)
            try:
                async with session.post(API_URL, headers=headers, json=payload, timeout=TIMEOUT) as resp:
                    text = await resp.text()
                    metrics["total"] += 1
                    prefix = x_init[:10] + ".."
                    if resp.status == 200 and "success" in text.lower():
                        metrics["success"] += 1
                        bal = extract_balance(text)
                        if bal is not None:
                            metrics["balances"][prefix] = bal
                        print(Fore.GREEN + f"[{TASK_ID_FIXED}] ✅ {prefix} | {text[:120].replace(chr(10),' ')}")
                        return True
                    else:
                        metrics["fail"] += 1
                        lowered = text.lower()
                        print(Fore.RED + f"[{TASK_ID_FIXED}] ❌ {prefix} | HTTP {resp.status} | {text[:120].replace(chr(10),' ')}")
                        if any(msg in lowered for msg in ["task not found","task reward is not defined","task already verified","timestamp manipulation"]):
                            x_init_status[x_init]["active"] = False
                            print(Fore.YELLOW + f"→ Marking {prefix} inactive (invalid/verified/timestamp).")
                            return False
            except asyncio.TimeoutError:
                metrics["timeouts"] += 1
                print(Fore.YELLOW + f"[{TASK_ID_FIXED}] ⚠️ TIMEOUT (attempt {attempt}) - {x_init[:10]}..")
            await asyncio.sleep(0.3 + random.uniform(0,0.5))
        return False

async def run_batch(session, batch_num):
    print(Fore.CYAN + f"\n--- Batch {batch_num} starting | {REQUESTS_PER_BATCH} requests | concurrency={CONCURRENCY} ---")
    tasks = []
    active_keys = [x for x, s in x_init_status.items() if s.get("active", True)]
    if not active_keys:
        print(Fore.YELLOW + "No active x-init-data left. Stopping.")
        raise asyncio.CancelledError
    for _ in range(REQUESTS_PER_BATCH):
        x = random.choice(active_keys)
        tasks.append(asyncio.create_task(send_for_x(session, x)))
    chunk = max(50, CONCURRENCY*2)
    for i in range(0, len(tasks), chunk):
        await asyncio.gather(*tasks[i:i+chunk])
    print(Fore.MAGENTA + f"Batch {batch_num} summary: success={metrics['success']} fail={metrics['fail']} timeouts={metrics['timeouts']} total={metrics['total']}")
    if metrics["balances"]:
        print(Fore.BLUE + "Balances sample:")
        for k, v in list(metrics["balances"].items())[:5]:
            print(Fore.BLUE + f"  {k} => {v}")
    await asyncio.sleep(PAUSE_AFTER_BATCH)

async def main():
    async with aiohttp.ClientSession() as session:
        batch = 1
        try:
            while True:
                await run_batch(session, batch)
                batch += 1
        except asyncio.CancelledError:
            print(Fore.YELLOW + "Stopped (no active accounts).")
        except KeyboardInterrupt:
            print(Fore.YELLOW + "\nStopped by user.")

if __name__ == "__main__":
    print(Fore.CYAN + f"🚀 Runner for task {TASK_ID_FIXED} ({REQUESTS_PER_BATCH} req/batch, {PAUSE_AFTER_BATCH}s pause)")
    asyncio.run(main())
