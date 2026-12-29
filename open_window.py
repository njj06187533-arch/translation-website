from pathlib import Path
import sys
from app import open_desktop
from urllib.parse import urlsplit

if __name__ == '__main__':
    url = urlsplit(sys.argv[1])
    if url.scheme == 'http' and url.hostname == '127.0.0.1' and url.port:
        open_desktop(sys.argv[1], Path(__file__).resolve().parent / 'data')
