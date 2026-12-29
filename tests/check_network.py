"""Check cloud connectivity without credentials or document content."""
import urllib.error
import urllib.request

if __name__ == '__main__':
    try:
        with urllib.request.urlopen('https://api.siliconflow.cn/v1/models',timeout=12) as response:
            print('API_REACHABLE HTTP',response.status)
    except urllib.error.HTTPError as error:
        print('API_REACHABLE HTTP',error.code)
    except Exception as error:
        print('API_UNREACHABLE',type(error).__name__,str(error))
