import subprocess, psutil, shlex
REG={}; SCHEMAS=[]
def tool(name,desc,props=None,required=None):
    def d(f):
        REG[name]=f
        SCHEMAS.append({"type":"function","function":{"name":name,"description":desc,
            "parameters":{"type":"object","properties":props or {},"required":required or []}}})
        return f
    return d
def run(name,args):
    if name not in REG: return {"error":"nieznane narzedzie"}
    try: return REG[name](**args)
    except Exception as e: return {"error":str(e)}

@tool("open_app","Otwiera aplikacje na Macu",{"name":{"type":"string"}},["name"])
def open_app(name):
    r=subprocess.run(["open","-a",name],capture_output=True,text=True)
    return {"ok":name} if r.returncode==0 else {"error":(r.stderr or "nie znaleziono aplikacji").strip()}

@tool("system_stats","Zwraca CPU, RAM i baterie MacBooka")
def system_stats():
    b=psutil.sensors_battery()
    return {"cpu":psutil.cpu_percent(0.3),"ram":psutil.virtual_memory().percent,
            "battery":b.percent if b else None,"charging":b.power_plugged if b else None}

@tool("get_volume","Zwraca aktualna glosnosc 0-100")
def get_volume():
    r=subprocess.run(["osascript","-e","output volume of (get volume settings)"],capture_output=True,text=True)
    try: return {"level":int(r.stdout.strip())}
    except ValueError: return {"level":None}

@tool("set_volume","Ustawia glosnosc 0-100",{"level":{"type":"integer"}},["level"])
def set_volume(level):
    subprocess.run(["osascript","-e",f"set volume output volume {max(0,min(100,int(level)))}"]); return {"ok":level}

@tool("remember","Zapamietuje fakt o uzytkowniku na stale",{"fact":{"type":"string"}},["fact"])
def remember(fact):
    if MEM is None: return {"error":"pamiec niedostepna"}
    MEM.remember(fact); return {"ok":True}
MEM=None

ROUTER=None
@tool("lan_devices","Lista urzadzen w sieci lokalnej (DHCP MikroTik)")
def lan_devices():
    if ROUTER is None: return {"error":"router niedostepny"}
    return ROUTER.leases()
@tool("interface_toggle","Wlacza/wylacza interfejs MikroTika",{"name":{"type":"string"},"enable":{"type":"boolean"}},["name","enable"])
def interface_toggle(name,enable):
    if ROUTER is None: return {"error":"router niedostepny"}
    return ROUTER.toggle(name,enable)
