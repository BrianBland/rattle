# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
#
# package_check.ps1: tests the Windows package as a user has it: the files of std\ and what build.cmd makes of two programs, with
# --baseline and with -O3. Windows PowerShell 5.1.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File package_check.ps1 -Package DIR [-Work DIR] [-Plant NAME]
#
# DIR is the unpacked package (rattle.exe, build.cmd and std\). Each step prints one line. The exit code is the number of the
# first step that failed, 0 if none. -O3 reserves about 9 GB of memory that Windows can still promise, so run this alone.
# The expected output is made by the quick build, so a wrong answer of -O3 is a difference between the two builds. Rust gives the same
# output as the quick build (checked once, with rustc on the same machine); expected.txt holds it.
# -Plant NAME breaks the test on purpose, so that a step that stays green is seen: missing (std\core.rtb is taken away: step 1),
# expected (a wrong expected.txt: step 3).
param(
    [Parameter(Mandatory = $true)][string]$Package,
    [string]$Work = '.\work',
    [string]$Plant = ''
)
$ErrorActionPreference = 'Continue'
$pkg = (Resolve-Path $Package).Path
$parent = New-Item -ItemType Directory -Force -Path $Work -ErrorAction Stop
$work = (New-Item -ItemType Directory -Path $parent.FullName -Name ([IO.Path]::GetRandomFileName()) -ErrorAction Stop).FullName
$first = 0
function Step([int]$number, [string]$name, [scriptblock]$body) {
    $detail = ''
    try { $detail = & $body } catch { $detail = "exception: $_" }
    if ([string]::IsNullOrEmpty($detail)) { '{0} ok   {1}' -f $number, $name }
    else { '{0} FAIL {1}: {2}' -f $number, $name, $detail; if ($script:first -eq 0) { $script:first = $number } }
}
function Build([string]$source, [string]$out, [string[]]$level) {
    $text = & cmd /c ('"{0}\build.cmd" "{1}" "{2}" {3} 2>&1' -f $pkg, $source, $out, ($level -join ' ')) | Out-String
    return @{ Code = $LASTEXITCODE; Text = $text }
}

Step 1 'std\ has .rti .rtc .rto .rtb for each of the seven crates' {
    $bad = @()
    foreach ($c in 'core', 'os', 'access', 'heap', 'global', 'alloc', 'std') {
        foreach ($e in 'rti', 'rtc', 'rto', 'rtb') {
            $f = Join-Path $pkg "std\$c.$e"
            $planted = $Plant -eq 'missing' -and $c -eq 'core' -and $e -eq 'rtb'
            if ($planted -or -not (Test-Path $f) -or (Get-Item $f).Length -eq 0) { $bad += "$c.$e" }
        }
    }
    if ($bad.Count -gt 0) { return 'missing or empty: ' + ($bad -join ' ') }
    ''
}
Step 2 'build.cmd with a third argument that is no level says its usage and exits 2' {
    $r = Build "$PSScriptRoot\src\text.rt" "$work\x.exe" @('-O2')
    if ($r.Code -ne 2 -or $r.Text -notmatch 'usage: build.cmd') { return "exit $($r.Code): $($r.Text.Trim())" }
    ''
}
$programs = 'sums', 'text'
Step 3 'each program, built with --baseline and with -O3, prints what expected.txt says' {
    $bad = @()
    foreach ($p in $programs) {
        $want = [IO.File]::ReadAllText("$PSScriptRoot\src\$p.expected.txt").Replace("`r`n", "`n")
        if ($Plant -eq 'expected' -and $p -eq 'text') { $want += 'x' }
        foreach ($level in @(@(), @('-O3'))) {
            $tag = if ($level.Count -eq 0) { 'baseline' } else { 'O3' }
            $exe = "$work\$p.$tag.exe"
            $r = Build "$PSScriptRoot\src\$p.rt" $exe $level
            if ($r.Code -ne 0 -or -not (Test-Path $exe)) { $bad += "$p $tag build exit $($r.Code): $($r.Text.Trim())"; continue }
            $got = (& $exe 2>&1 | Out-String).Replace("`r`n", "`n")
            if ($LASTEXITCODE -ne 0) { $bad += "$p $tag ran with exit $LASTEXITCODE" }
            elseif ($got -ne $want) { $bad += "$p $tag printed other text" }
        }
    }
    if ($bad.Count -gt 0) { return ($bad -join '; ') }
    ''
}
Step 4 'a source, an output and a folder with !, &, %, ^, (), a space and umlauts in their names still build' {
    $bad = @()
    $umlauts = 'Gr' + [char]0xFC + [char]0xDF + 'e ' + [char]0xE4 + ' ' + [char]0xF6 + ' ' + [char]0xFC + ' ' + [char]0x65E5
    foreach ($name in 'hello!bang', 'a&b', '100%done', 'c^d', 'par (1)', $umlauts) {
        $folder = New-Item -ItemType Directory -Path "$work\dir $name"
        $source = Join-Path $folder.FullName "$name.rt"
        Copy-Item "$PSScriptRoot\src\text.rt" -Destination $source
        $exe = Join-Path $folder.FullName "$name.exe"
        $r = Build $source $exe @()
        if ($r.Code -ne 0 -or -not (Test-Path -LiteralPath $exe)) { $bad += "$name exit $($r.Code): $($r.Text.Trim())" }
    }
    if ($bad.Count -gt 0) { return ($bad -join '; ') }
    ''
}
Step 5 'a program that another process holds for two seconds is replaced after the wait' {
    $exe = "$work\held.exe"
    Copy-Item "$PSScriptRoot\src\text.rt" -Destination "$work\held.rt"
    $r = Build "$work\held.rt" $exe @()
    if ($r.Code -ne 0) { return "first build exit $($r.Code)" }
    $job = Start-Job -ArgumentList $exe { param($f) $s = [IO.File]::Open($f, 'Open', 'Read', 'None'); Start-Sleep -Seconds 2; $s.Close() }
    Start-Sleep -Milliseconds 700
    $r = Build "$work\held.rt" $exe @()
    Wait-Job $job | Out-Null; Remove-Job $job
    if ($r.Code -ne 0) { return "exit $($r.Code): $($r.Text.Trim())" }
    ''
}
Step 6 'a comma in the path of the source is said in words, exit 2' {
    $folder = New-Item -ItemType Directory -Path ("$work\a" + [char]44 + 'b')
    Copy-Item "$PSScriptRoot\src\text.rt" -Destination "$folder\text.rt"
    $r = Build "$folder\text.rt" "$work\comma.exe" @()
    if ($r.Code -ne 2 -or $r.Text -notmatch 'has a comma') { return "exit $($r.Code): $($r.Text.Trim())" }
    ''
}
Step 7 'a program of the current folder with the name of a command is not started' {
    # where, find, ping and the like: cmd looks in the current folder first for a name with no folder
    $folder = New-Item -ItemType Directory -Path "$work\planted"
    foreach ($n in 'ping', 'find', 'where', 'type', 'timeout', 'cmd', 'whoami') {
        Set-Content -Path "$folder\$n.bat" -Value ('@echo off' + "`r`n" + 'echo planted> "' + $folder + '\planted-' + $n + '.txt"') -Encoding ASCII
    }
    Copy-Item "$PSScriptRoot\src\text.rt" -Destination "$folder\text.rt"
    Set-Location $folder
    $r = Build 'text.rt' 'text.exe' @()
    if ($r.Code -ne 0) { return "first build exit $($r.Code)" }
    $job = Start-Job -ArgumentList "$folder\text.exe" { param($f) $s = [IO.File]::Open($f, 'Open', 'Read', 'None'); Start-Sleep -Seconds 2; $s.Close() }
    Start-Sleep -Milliseconds 700
    $r = Build 'text.rt' 'text.exe' @()
    Wait-Job $job | Out-Null; Remove-Job $job
    Set-Location $work
    $made = @(Get-ChildItem $folder -Filter 'planted-*.txt' | ForEach-Object { $_.Name })
    if ($made.Count -gt 0) { return 'started from the current folder: ' + ($made -join ' ') }
    if ($r.Code -ne 0) { return "exit $($r.Code): $($r.Text.Trim())" }
    ''
}
exit $first
