"""Optional development helper: draw app icon and compile the tiny Windows launcher."""
from pathlib import Path
import subprocess
from PIL import Image, ImageDraw

root=Path(__file__).resolve().parent
image=Image.new('RGBA',(256,256))
d=ImageDraw.Draw(image)
d.rounded_rectangle((0,0,255,255),radius=54,fill='#3265d9')
d.polygon([(60,52),(143,52),(181,90),(181,206),(60,206)],fill='white')
d.polygon([(143,52),(143,90),(181,90)],fill='#b9ceff')
for y,end in [(118,153),(143,153),(169,130)]:
    d.rounded_rectangle((85,y,end,y+9),radius=3,fill='#3265d9')
d.line([(179,143),(211,171),(179,199)],fill='#b9ceff',width=12,joint='curve')
image.save(root/'public'/'app.ico',sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(256,256)])
compiler=Path('C:/Windows/Microsoft.NET/Framework64/v4.0.30319/csc.exe')
subprocess.run([str(compiler),'/nologo','/target:winexe','/out:'+str(root/'译页.exe'),'/win32icon:'+str(root/'public'/'app.ico'),'/reference:System.Windows.Forms.dll',str(root/'Launcher.cs')],check=True)
