# Links the plugin into a QGIS profile (directory junction), so edits in the repo are live
# after a plugin reload (Plugin Reloader) or a QGIS restart.
#
#   .\install.ps1                         # QGIS4, profile "default"
#   .\install.ps1 -QgisDir QGIS3          # QGIS 3.x
#   .\install.ps1 -Profile work
#   .\install.ps1 -Uninstall
param(
    [string]$QgisDir = "QGIS4",
    [string]$Profile = "default",
    [switch]$Uninstall
)
$ErrorActionPreference = "Stop"
$src = Join-Path $PSScriptRoot "qgis_command_line"
$plugins = Join-Path $env:APPDATA "QGIS\$QgisDir\profiles\$Profile\python\plugins"
$dst = Join-Path $plugins "qgis_command_line"

if ($Uninstall) {
    if (Test-Path $dst) {
        # Removing a junction removes only the link, never the repo files.
        (Get-Item $dst).Delete()
        Write-Host "Removed link $dst"
    }
    return
}
New-Item -ItemType Directory -Force $plugins | Out-Null
if (Test-Path $dst) {
    $item = Get-Item $dst
    if ($item.LinkType -ne "Junction") { throw "$dst exists and is not a link; remove it manually." }
    $item.Delete()
}
New-Item -ItemType Junction -Path $dst -Target $src | Out-Null
Write-Host "Linked $dst -> $src"
Write-Host "Start QGIS, then Plugins > Manage and Install Plugins > Installed > enable 'Command Line'."
