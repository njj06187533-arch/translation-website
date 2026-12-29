import re
from urllib.request import Request,urlopen
base='http://127.0.0.1:18976'
with urlopen(base) as response:
    html=response.read().decode()
token=re.search(r'name="app-token" content="([^"]+)"',html)[1]
with urlopen(Request(base+'/api/shutdown',data=b'{}',headers={'X-App-Token':token})) as response:
    print(response.status)
