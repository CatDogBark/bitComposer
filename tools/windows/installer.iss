; Inno Setup script for bitComposer on Windows: the player's folder build
; (bitComposer.exe with Qt and libopenmpt beside it in _internal), the command
; line (bitcomposer-cli.exe), the licenses of what the folder carries of other
; projects' work (THIRD-PARTY.txt names them), a Start menu entry and an
; uninstaller. Built by .github/workflows/windows.yml with the version passed
; in from the package.
;
; Installs for the current user by default (no administrator prompt, and the
; player's UPDATE button can run the next installer quietly); the first
; page offers all users instead, and an update keeps whichever was chosen.
; UPDATE runs this with /SILENT /SUPPRESSMSGBOXES /NORESTART
; /CLOSEAPPLICATIONS /RELAUNCH=1: a progress bar, then the player again.
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef AppNumVersion
  #define AppNumVersion "0.0.0.0"
#endif

[Setup]
AppId={{9D1D5E6A-2B4C-4A8E-9F3B-bitComposer01}
AppName=bitComposer
AppVersion={#AppVersion}
; The setup's own version details match the executables' (product name,
; version), which code signing checks on every signed file.
VersionInfoVersion={#AppNumVersion}
VersionInfoProductName=bitComposer
VersionInfoProductVersion={#AppNumVersion}
VersionInfoProductTextVersion={#AppVersion}
; What the player sends over the network (the update check, which can be
; turned off), shown before installing.
InfoBeforeFile=tools\windows\privacy.txt
AppPublisher=Enlightened Solutions LLC
AppCopyright=Copyright (c) 2026 Enlightened Solutions LLC
AppContact=catdogbark@pm.me
AppPublisherURL=https://github.com/CatDogBark/bitComposer
AppSupportURL=https://github.com/CatDogBark/bitComposer/issues
DefaultDirName={autopf}\bitComposer
DefaultGroupName=bitComposer
; Installed apps shows the version in a column of its own: the name alone,
; not Inno's "bitComposer version 2.2.0" beside it.
UninstallDisplayName=bitComposer
UninstallDisplayIcon={app}\bitComposer.exe
SetupIconFile=build\bitcomposer.ico
; Paths below are relative to the repository root, not to this script.
SourceDir=..\..
OutputDir=.
OutputBaseFilename=bitComposer-setup
Compression=lzma2
SolidCompression=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
CloseApplications=yes
; The Run value above is per user by design, in either install mode.
UsedUserAreasWarning=no
#ifdef Signed
; Release builds: the setup and its uninstaller signed by the "sign" tool
; the workflow passes to ISCC (/Ssign=..., Azure Artifact Signing).
SignTool=sign
SignedUninstaller=yes
#endif
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern

[Registry]
; Start at login is the player's own setting (its per-user Run value); the
; installer never writes it, the uninstaller takes it out.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "bitComposer"; ValueType: none; Flags: uninsdeletevalue dontcreatekey

[InstallDelete]
; The bundle's file set changes between versions (Qt's in particular): clear
; the old one rather than leave stale libraries beside the new.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "dist\bitComposer\*"; DestDir: "{app}"; Excludes: "\LICENSE-libopenmpt.txt"; Flags: ignoreversion recursesubdirs createallsubdirs
; libopenmpt's BSD license goes with its DLLs. The workflow copies it into the
; folder from libopenmpt's own zip; named here, a build without it fails.
Source: "dist\bitComposer\LICENSE-libopenmpt.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
; The player names itself CatDogBark.bitComposer to Windows (app.py, APP_ID).
; A shortcut that carries the same name is how Windows knows what to call it:
; without it the tray note's header read the raw "CatDogBark.bitComposer".
Name: "{group}\bitComposer"; Filename: "{app}\bitComposer.exe"; AppUserModelID: "CatDogBark.bitComposer"
; The command line opens in the user's Music folder, since -d defaults to the
; folder it runs in and the program folder is no place for songs (read-only
; on an all-users install). cmd reads %USERPROFILE% when the shortcut is
; opened, so it is each user's own; Inno's {%USERPROFILE} would be the
; installing user's. Without a Music folder the profile folder does, and
; the help shows either way. The program's folder goes on the prompt's PATH,
; so bitcomposer-cli runs by its name there, as it did when the prompt opened
; in the program's folder. The command is quoted once more as a whole,
; because cmd /k takes off the first and the last quote of a line with more
; than two.
Name: "{group}\bitComposer command line"; Filename: "{cmd}"; Parameters: "/k ""set ""PATH={app};%PATH%"" & cd /d ""%USERPROFILE%\Music"" 2>nul || cd /d ""%USERPROFILE%"" & bitcomposer-cli --help"""
Name: "{group}\Uninstall bitComposer"; Filename: "{uninstallexe}"
Name: "{autodesktop}\bitComposer"; Filename: "{app}\bitComposer.exe"; AppUserModelID: "CatDogBark.bitComposer"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Run]
Filename: "{app}\bitComposer.exe"; Description: "Start bitComposer"; Flags: nowait postinstall skipifsilent
; As the user who pressed UPDATE, not as the administrator an all-users
; install runs as (the entry above is so by default, being postinstall).
Filename: "{app}\bitComposer.exe"; Flags: nowait runasoriginaluser; Check: Relaunch

[Code]
// The player holds a mutex while it runs (bitcomposer/player/app.py,
// hold_running_mutex). Uninstalling under it left the player running and its
// files behind, so the uninstaller asks for it to be quit first. Setup does
// not ask (no AppMutex): during UPDATE the player quits only after it has
// started the installer, and with message boxes suppressed that check could
// cancel the update.
//
// The mutex's name carries the folder the player runs from, so a player holds
// up the uninstall of its own folder and of no other (one user's copy never
// blocks another user's), and the player makes it in its session's namespace
// and as Global\, where an uninstaller started from another session (a remote
// shell, a deployment tool, another user) finds it. Players before 2.3.0 held
// bitComposer-player-running alone, in their session; that name is not
// checked: UPDATE puts this uninstaller in with the new player, the old one
// having quit, so an older player still running when this uninstaller runs
// is one from another folder (the zip copy, the other install mode), which
// must not block it.
const
  PlayerMutexPrefix = 'bitComposer-player-running-';

// The player's UPDATE button asks for the player back after a quiet install;
// any other silent install (a script, a package manager) does not get one.
function Relaunch: Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:RELAUNCH|0}') = '1');
end;

// The name of the mutex a player running from {app} holds, as app.py's
// running_mutex_name makes it: the folder spelt with backslashes, none at the
// end, A to Z in lower case (LowerCase changes those letters alone, and
// app.py no others), then the SHA-256 of that string as UTF-16LE.
function PlayerMutexName: String;
var
  Folder: String;
begin
  Folder := ExpandConstant('{app}');
  StringChangeEx(Folder, '/', '\', True);
  Folder := LowerCase(RemoveBackslash(Folder));
  Result := PlayerMutexPrefix + GetSHA256OfUnicodeString(Folder);
end;

// Retry until the player is gone; Cancel ends the uninstall. With message
// boxes suppressed the answer is Cancel, so a quiet uninstall never waits
// for an answer nobody can give. Found by its Global\ name alone, the player
// runs in another session, whose tray is not on this desktop.
function InitializeUninstall: Boolean;
var
  Mutex, Where: String;
begin
  Mutex := PlayerMutexName;
  Result := True;
  while Result and CheckForMutexes(Mutex + ',Global\' + Mutex) do begin
    if CheckForMutexes(Mutex) then
      Where := 'Quit it from its icon in the taskbar''s tray (the ^ by the clock), then press Retry.'
    else
      Where := 'It runs for another user or in another session: quit it there, then press Retry.';
    Result := SuppressibleMsgBox('bitComposer is running. ' + Where,
      mbError, MB_RETRYCANCEL, IDCANCEL) = IDRETRY;
  end;
end;
