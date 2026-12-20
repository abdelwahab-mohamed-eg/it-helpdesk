# Asset agent

One file per Windows PC: `IT-Asset-Report.bat`. Double click it and the machine
registers itself in the helpdesk - hostname, BIOS serial, manufacturer, model,
chassis type, CPU, RAM, system disk, Windows version, IPv4, MAC address and the
user signed in.

`asset-report-guide-ar.pdf` is the one-page Arabic guide for whoever rolls it
out. The short version:

1. On the server, print the token:

       docker exec it-helpdesk python manage_agent_token.py --show

2. Open `IT-Asset-Report.bat` in Notepad and paste it into the line
   `set "ASSET_TOKEN="`. Save. This is done once per file.
3. Double click the file on a PC. It prints whether the machine was registered
   or already known and just refreshed.
4. If the server address changes, edit `set "ASSET_SERVER=..."` at the top.
5. For a GPO start-up script, put the file on a share and pass `/quiet` as the
   script parameter so it never waits for a keypress.

Notes:

- Nothing is installed and no admin rights are needed. The PowerShell is inside
  the `.bat`, so there is no second file to copy.
- A report only writes hardware fields. The employee, location, status, notes,
  tag and name a person set by hand are never touched, and the same PC reporting
  every day updates its row instead of creating a new one.
- The token is not in the repository. Do not commit a real one: the file in git
  ships with an empty `ASSET_TOKEN` line.
- `python manage_agent_token.py --rotate` replaces the token; every PC then needs
  the new value.
