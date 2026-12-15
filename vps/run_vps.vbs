' Runs run_vps.ps1 with no console window (used by the scheduled task).
Set fso = CreateObject("Scripting.FileSystemObject")
here = fso.GetParentFolderName(WScript.ScriptFullName)
cmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File """ & here & "\run_vps.ps1"""
CreateObject("WScript.Shell").Run cmd, 0, True
