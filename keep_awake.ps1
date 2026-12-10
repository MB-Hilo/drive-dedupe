# Keep Windows from idle-sleeping while a long scan runs; the display may still turn off.
# Usage: powershell -File keep_awake.ps1 -ProcessId <pid of the python scan>
param([Parameter(Mandatory)][int]$ProcessId)
Add-Type -Name P -Namespace W -MemberDefinition '[DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint f);'
# ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_AWAYMODE_REQUIRED
[W.P]::SetThreadExecutionState(0x80000041) | Out-Null
while (Get-Process -Id $ProcessId -ErrorAction SilentlyContinue) { Start-Sleep -Seconds 60 }
[W.P]::SetThreadExecutionState(0x80000000) | Out-Null
