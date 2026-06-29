# BlenderMind launcher — starts visible Blender + backend + Next.js UI.
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$blender  = "A:\Blender\Blender 5.1.0\blender.exe"
$python   = "A:\Anaconda\Download\python.exe"

Write-Host "1/3  Launching Blender (visible) with socket server..." -ForegroundColor Cyan
Start-Process -FilePath $blender -ArgumentList '--python', "$root\blender_server.py"

Write-Host "2/3  Starting FastAPI backend on http://127.0.0.1:8000 ..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList '-NoExit','-Command', `
  "cd '$root\backend'; & '$python' -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload" `
  -WindowStyle Normal

Write-Host "3/3  Starting Next.js UI on http://localhost:3000 ..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList '-NoExit','-Command', `
  "cd '$root\frontend'; `$env:TEMP='D:\Temp'; npx next dev --port 3000" `
  -WindowStyle Normal

Start-Sleep -Seconds 8
Start-Process "http://localhost:3000"
Write-Host "Done. Set CEREBRAS_API_KEY in the backend terminal if not already set." -ForegroundColor Green
