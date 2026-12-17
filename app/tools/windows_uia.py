"""Windows UI Automation adapter using the built-in .NET UIAutomation APIs.

All PowerShell is static; requests are supplied as JSON on stdin so titles,
locators, and values are never interpolated into executable code.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from typing import Any


_SCRIPT = r'''
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$request = [Console]::In.ReadToEnd() | ConvertFrom-Json
$root = [System.Windows.Automation.AutomationElement]::RootElement
$walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
$items = [System.Collections.Generic.List[object]]::new()
function Read-Element($element) {
  $c = $element.Current
  $rect = $c.BoundingRectangle
  $left = [double]$rect.Left
  $top = [double]$rect.Top
  $width = [double]$rect.Width
  $height = [double]$rect.Height
  if ([double]::IsNaN($left) -or [double]::IsInfinity($left)) { $left = 0 }
  if ([double]::IsNaN($top) -or [double]::IsInfinity($top)) { $top = 0 }
  if ([double]::IsNaN($width) -or [double]::IsInfinity($width) -or $width -lt 0) { $width = 0 }
  if ([double]::IsNaN($height) -or [double]::IsInfinity($height) -or $height -lt 0) { $height = 0 }
  $item = [ordered]@{
    name = ([string]$c.Name).Substring(0, [Math]::Min(256, ([string]$c.Name).Length)); automation_id = ([string]$c.AutomationId).Substring(0, [Math]::Min(256, ([string]$c.AutomationId).Length))
    control_type = [string]$c.ControlType.ProgrammaticName
    enabled = [bool]$c.IsEnabled; offscreen = [bool]$c.IsOffscreen
    keyboard_focus = [bool]$c.HasKeyboardFocus
    password = [bool]$c.IsPassword; hwnd = [int]$c.NativeWindowHandle
    process_id = [int]$c.ProcessId
    bounds = @{ left=$left; top=$top; width=$width; height=$height }
  }
  try { $item.window_state = [string]$element.GetCurrentPattern([System.Windows.Automation.WindowPattern]::Pattern).Current.WindowVisualState } catch {}
  try {
    $value = [string]$element.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).Current.Value
    $item.value = $value
  } catch {}
  try {
    $item.toggle_state = [string]$element.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern).Current.ToggleState
  } catch {}
  try {
    $item.selection_state = [bool]$element.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern).Current.IsSelected
  } catch {}
  try { $item.expanded = [bool]$element.GetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern).Current.ExpandCollapseState -eq 'Expanded' } catch {}
  return $item
}
function Walk($element, [int]$depth) {
  if ($items.Count -ge $request.limit) { return }
  try { $items.Add((Read-Element $element)) } catch { return }
  if ($depth -ge $request.max_depth) { return }
  try { $child = $walker.GetFirstChild($element) } catch { return }
  while ($null -ne $child -and $items.Count -lt $request.limit) {
    Walk $child ($depth + 1)
    try { $child = $walker.GetNextSibling($child) } catch { break }
  }
}
$windows = $root.FindAll([System.Windows.Automation.TreeScope]::Children, [System.Windows.Automation.Condition]::TrueCondition)
if ($request.operation -eq 'windows') {
  $result = @($windows | ForEach-Object { Read-Element $_ } | Select-Object -First $request.limit)
} else {
  $windowMatches = @($windows | Where-Object { $_.Current.Name -ceq [string]$request.window_title })
  if ($request.PSObject.Properties.Name -contains 'target_process_id') {
    $targetPid = [int]$request.target_process_id
    if ($targetPid -gt 0) {
      $windowMatches = @($windowMatches | Where-Object { $_.Current.ProcessId -eq $targetPid })
    }
  }
  if ($windowMatches.Count -ne 1) { throw $(if ($windowMatches.Count -eq 0) { 'Window not found by exact title' } else { 'Window title is ambiguous' }) }
  $window = $windowMatches[0]
  if ($request.operation -eq 'inspect') {
    Walk $window 0
    $result = @{ window = (Read-Element $window); elements = @($items); truncated = ($items.Count -ge $request.limit) }
  } elseif ($request.operation -eq 'window_action') {
    if ($window.Current.ProcessId -eq [int]$request.owner_process_id -and $request.action -ne 'focus') {
      throw 'VESPER window management is protected'
    }
    $pattern=$window.GetCurrentPattern([System.Windows.Automation.WindowPattern]::Pattern)
    $expected=''
    switch ([string]$request.action) {
      'focus' { $window.SetFocus() }
      'minimize' { $pattern.SetWindowVisualState([System.Windows.Automation.WindowVisualState]::Minimized); $expected='Minimized' }
      'maximize' { $pattern.SetWindowVisualState([System.Windows.Automation.WindowVisualState]::Maximized); $expected='Maximized' }
      'restore' { $pattern.SetWindowVisualState([System.Windows.Automation.WindowVisualState]::Normal); $expected='Normal' }
      'close' { $pattern.Close(); $result=@{ action='close'; submitted=$true; verified=$false }; break }
      default { throw 'Unsupported window action' }
    }
    if ($request.action -ne 'close') {
      Start-Sleep -Milliseconds 100
      $after=Read-Element $window
      $verified=if ($request.action -eq 'focus') { [bool]$after.keyboard_focus } else { $after.window_state -eq $expected }
      $result=@{ action=[string]$request.action; window=$after; verified=[bool]$verified }
    }
  } elseif ($request.operation -eq 'read_value') {
    $foundElements = [System.Collections.Generic.List[object]]::new()
    $script:uiaVisited = 0
    function Find-Value-Element($element, [int]$depth) {
      if ($depth -gt 20 -or $foundElements.Count -gt 1 -or $script:uiaVisited -ge 5000) { return }
      $script:uiaVisited++
      try {
        $c=$element.Current
        $loc=$request.locator
        $ok=(!$loc.automation_id -or $c.AutomationId -ceq [string]$loc.automation_id) -and
            (!$loc.name -or $c.Name -ceq [string]$loc.name) -and
            (!$loc.control_type -or $c.ControlType.ProgrammaticName -ceq [string]$loc.control_type)
        if ($ok -and ($loc.automation_id -or $loc.name)) { $foundElements.Add($element); return }
        $child=$walker.GetFirstChild($element)
        while ($null -ne $child -and $foundElements.Count -lt 2) { Find-Value-Element $child ($depth+1); $child=$walker.GetNextSibling($child) }
      } catch {}
    }
    Find-Value-Element $window 0
    if ($foundElements.Count -ne 1) { throw $(if ($foundElements.Count -eq 0) { 'Control not found' } else { 'Control locator is ambiguous' }) }
    $target=$foundElements[0]
    $current=$target.Current
    if ($current.IsPassword) { throw 'Sensitive password controls cannot be read' }
    $metadata=Read-Element $target
    $result=@{ control=$metadata; verified=$true }
  } else {
    if ($window.Current.ProcessId -eq [int]$request.owner_process_id) {
      throw 'VESPER controls are protected from desktop automation'
    }
    $foundElements = [System.Collections.Generic.List[object]]::new()
    $script:uiaVisited = 0
    function Find-Element($element, [int]$depth) {
      if ($depth -gt 20 -or $foundElements.Count -gt 1 -or $script:uiaVisited -ge 5000) { return }
      $script:uiaVisited++
      try {
        $c=$element.Current
        $loc=$request.locator
        $ok=(!$loc.automation_id -or $c.AutomationId -ceq [string]$loc.automation_id) -and
            (!$loc.name -or $c.Name -ceq [string]$loc.name) -and
            (!$loc.control_type -or $c.ControlType.ProgrammaticName -ceq [string]$loc.control_type)
        if ($ok -and ($loc.automation_id -or $loc.name)) { $foundElements.Add($element); return }
        $child=$walker.GetFirstChild($element)
        while ($null -ne $child -and $foundElements.Count -lt 2) { Find-Element $child ($depth+1); $child=$walker.GetNextSibling($child) }
      } catch {}
    }
    Find-Element $window 0
    if ($foundElements.Count -ne 1) { throw $(if ($foundElements.Count -eq 0) { 'Control not found' } else { 'Control locator is ambiguous' }) }
    $target=$foundElements[0]; $current=$target.Current
    $toggleBefore=$null
    if ([string]$request.action -eq 'toggle') {
      try { $toggleBefore=[string]$target.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern).Current.ToggleState } catch {}
    }
    if ($current.IsPassword) { throw 'Sensitive password controls cannot be automated' }
    if (-not $current.IsEnabled -and $request.action -ne 'focus') { throw 'Control is disabled' }
    switch ([string]$request.action) {
      'invoke' { $target.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke() }
      'set_value' { $target.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).SetValue([string]$request.value) }
      'select' { $target.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern).Select() }
      'focus' { $target.SetFocus() }
      'toggle' { $target.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern).Toggle() }
      default { throw 'Unsupported UI Automation action' }
    }
    Start-Sleep -Milliseconds 150
    $after=Read-Element $target
    $verified=$false
    if ($request.action -eq 'set_value') {
      try { $observed=$target.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).Current.Value; $verified=($observed -ceq [string]$request.value) } catch {}
    } elseif ($request.action -eq 'toggle') {
      try {
        $toggleAfter=[string]$target.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern).Current.ToggleState
        $verified=($toggleBefore -ne $toggleAfter)
      } catch {}
    }
    $result=@{ action=[string]$request.action; target=$after; verified=$verified }
  }
}
ConvertTo-Json -InputObject $result -Depth 8 -Compress
'''


class UIAutomationError(RuntimeError):
    """The UIA operation was unsupported or could not be completed safely."""


def _is_windows():
    return os.name == "nt"


def _invoke(request: dict[str, Any], cancellation_event=None, timeout: float = 8.0):
    if not _is_windows():
        raise UIAutomationError("Windows UI Automation is available only on Windows")
    if cancellation_event is not None and cancellation_event.is_set():
        raise UIAutomationError("UI Automation cancelled")
    process = subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _SCRIPT],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace", shell=False,
    )
    stdin = process.stdin
    stdout = process.stdout
    stderr = process.stderr
    if stdin is None or stdout is None or stderr is None:
        process.kill()
        process.wait(timeout=1)
        raise UIAutomationError("UI Automation pipes were unavailable")
    stdout_data, stderr_data = bytearray(), bytearray()
    overflow = [False]

    def drain(stream, target):
        while True:
            chunk = stream.read(4096)
            if not chunk:
                return
            if isinstance(chunk, str):
                chunk = chunk.encode("utf-8", errors="replace")
            target.extend(chunk)
            if len(target) > 512 * 1024:
                overflow[0] = True
                del target[:-512 * 1024]

    readers = [threading.Thread(target=drain, args=(stdout, stdout_data), daemon=True),
               threading.Thread(target=drain, args=(stderr, stderr_data), daemon=True)]
    for reader in readers:
        reader.start()
    payload = json.dumps(request, ensure_ascii=False)
    deadline = time.monotonic() + timeout
    try:
        stdin.write(payload)
        stdin.close()
        while process.poll() is None:
            if cancellation_event is not None and cancellation_event.is_set():
                process.kill()
                raise UIAutomationError("UI Automation cancelled")
            if time.monotonic() >= deadline:
                process.kill()
                raise UIAutomationError("UI Automation timed out")
            time.sleep(0.025)
        for reader in readers:
            reader.join(timeout=1)
        if overflow[0]:
            raise UIAutomationError("UI Automation response exceeded its size limit")
        stdout = stdout_data.decode("utf-8", errors="replace")
        stderr = stderr_data.decode("utf-8", errors="replace")
        if process.returncode:
            message = stderr.strip().splitlines()[-1:] or ["UI Automation failed"]
            raise UIAutomationError(message[0][:240])
        try:
            return json.loads(stdout)
        except json.JSONDecodeError as exc:
            raise UIAutomationError("UI Automation returned invalid data") from exc
    finally:
        if process.poll() is None:
            process.kill()
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            pass
        for reader in readers:
            reader.join(timeout=0.2)


def list_windows(*, cancellation_event=None):
    return {"ok": True, "windows": _invoke({"operation": "windows", "limit": 60}, cancellation_event)}


def _invoke_fresh(request: dict[str, Any], cancellation_event=None, timeout: float = 8.0):
    last_error = None
    for attempt in range(2):
        try:
            return _invoke(request, cancellation_event)
        except UIAutomationError as exc:
            last_error = exc
            if cancellation_event is not None and cancellation_event.is_set():
                raise
            if attempt == 0:
                time.sleep(0.05)
    raise last_error or UIAutomationError("UI Automation provider failure")


def inspect_window(window_title: str, *, target_process_id: int = 0, cancellation_event=None):
    title = str(window_title or "").strip()
    if not title or len(title) > 512:
        return {"ok": False, "error": "An exact bounded window title is required"}
    request = {"operation": "inspect", "window_title": title,
               "limit": 60, "max_depth": 8}
    if target_process_id:
        request["target_process_id"] = int(target_process_id)
    result = _invoke_fresh(request, cancellation_event)
    return {"ok": True, **result}


def act_on_control(window_title: str, locator: dict, action: str, value: str = "",
                   *, target_process_id: int = 0, cancellation_event=None):
    if action not in {"invoke", "set_value", "select", "focus", "toggle"}:
        return {"ok": False, "error": "Unsupported UI Automation action"}
    title = str(window_title or "").strip()
    if not title or len(title) > 512 or not isinstance(locator, dict):
        return {"ok": False, "error": "A window title and control locator are required"}
    clean_locator = {key: str(locator.get(key) or "")[:256]
                     for key in ("automation_id", "name", "control_type")}
    if not (clean_locator["automation_id"] or clean_locator["name"]):
        return {"ok": False, "error": "Locator must include an AutomationId or exact name"}
    if action == "set_value" and (not isinstance(value, str) or len(value) > 8192):
        return {"ok": False, "error": "Control value exceeds its limit"}
    request = {"operation": "act", "window_title": title,
               "owner_process_id": os.getpid(), "locator": clean_locator,
               "action": action, "value": value}
    if target_process_id:
        request["target_process_id"] = int(target_process_id)
    result = _invoke_fresh(request, cancellation_event)
    return {"ok": True, **result}


def read_control_value(window_title: str, locator: dict, *, target_process_id: int = 0,
                       cancellation_event=None):
    title = str(window_title or "").strip()
    if not title or len(title) > 512 or not isinstance(locator, dict):
        return {"ok": False, "error": "A window title and control locator are required"}
    clean_locator = {key: str(locator.get(key) or "")[:256]
                     for key in ("automation_id", "name", "control_type")}
    if not (clean_locator["automation_id"] or clean_locator["name"]):
        return {"ok": False, "error": "Locator must include an AutomationId or exact name"}
    request = {"operation": "read_value", "window_title": title,
               "locator": clean_locator}
    if target_process_id:
        request["target_process_id"] = int(target_process_id)
    result = _invoke_fresh(request, cancellation_event)
    return {"ok": True, **result}


def act_on_window(window_title: str, action: str, *, cancellation_event=None):
    if action not in {"focus", "minimize", "maximize", "restore", "close"}:
        return {"ok": False, "error": "Unsupported window action"}
    title = str(window_title or "").strip()
    if not title or len(title) > 512:
        return {"ok": False, "error": "An exact bounded window title is required"}
    result = _invoke({"operation": "window_action", "window_title": title,
                      "owner_process_id": os.getpid(), "action": action}, cancellation_event)
    return {"ok": True, **result}
