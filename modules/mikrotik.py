import routeros_api
class Router:
    def __init__(self,host,user,password,port=8728):
        self.pool=routeros_api.RouterOsApiPool(host,username=user,password=password,port=port,plaintext_login=True)
        self.api=self.pool.get_api()
    def leases(self):
        return [{"host":l.get("host-name","?"),"ip":l.get("address")} for l in self.api.get_resource("/ip/dhcp-server/lease").get()]
    def toggle(self,name,enable):
        r=self.api.get_resource("/interface"); t=r.get(name=name)
        if not t: return {"error":"brak interfejsu"}
        r.set(id=t[0]["id"],disabled="no" if enable else "yes"); return {"ok":name,"enabled":enable}
