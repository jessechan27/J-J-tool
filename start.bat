@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo.
echo   ==========================================
echo     丁—丁 Dr. J 研究所  BIOSTAT LAB      
echo     網址：http://127.0.0.1:8000
echo     關閉此視窗即停止網站
echo   ==========================================
echo.
python -c "import fastapi, lifelines, statsmodels, sklearn, seaborn" 2>nul || (
  echo 第一次使用，安裝必要套件中...
  python -m pip install -r requirements.txt
)
echo 網站啟動中，準備好後會自動開啟瀏覽器...
rem 等網站真的能連上才開瀏覽器（最多等 60 秒），避免開到「無法連上這個網站」
start "" /min powershell -NoProfile -WindowStyle Hidden -Command "$u='http://127.0.0.1:8000'; for($i=0; $i -lt 120; $i++){ try { Invoke-WebRequest $u -UseBasicParsing -TimeoutSec 2 | Out-Null; Start-Process $u; break } catch { Start-Sleep -Milliseconds 500 } }"
python -m uvicorn server.main:app --host 127.0.0.1 --port 8000
pause
