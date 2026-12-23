# VoIP Caller Identity

This Odoo module lets users choose an outbound caller identity (DID / brand) for each call made through the Odoo softphone. The selected identity is passed to the Asterisk/FreePBX server (`root@freepbx`) via a custom SIP header so that the outbound trunk can present the correct caller ID.

## Phone-only route and the Rocersa Phone shell

The softphone is available only on `/voip/phone`, the page loaded by the
Rocersa Phone Electron desktop app (`rocersa-phone/` in the workspace repo).
The browser PWA route was tried and rejected: a web app cannot reliably raise
itself from minimised/background or sit always-on-top on Windows.

- `/voip/phone` renders the normal Odoo webclient assets with no navbar, no
  action manager and the softphone full-screen. `ir.http` adds
  `voip_phone_route` to `session_info`; the client guard only starts the SIP
  user agent on that route and only when `window.rocersaPhone.isDesktop` is
  present (i.e. inside the desktop shell). Browser tabs and the main Odoo
  webclient get no softphone and no SIP registration.
- The Electron shell has a single-instance lock, so one machine holds one SIP
  registration. Its Windows `MachineGuid` is attached to the SIP Contact URI
  (`rocersa-phone-<machine-id>`) and recorded on `voip.phone.device` when the
  Registerer reaches Registered. The machine ID is shown in the softphone
  header and the shell tray tooltip.
- The phone page emits `rocersa-phone:incoming-call`,
  `rocersa-phone:call-accepted`, `rocersa-phone:call-ended` and
  `rocersa-phone:registered` window events. The shell's preload forwards them
  over IPC; on an incoming call the shell restores, shows, raises and flashes
  the window.
- The outbound caller-ID selector loads the user's allowed identities and
  configuration (global identities are visible to base users; config is read
  server-side), and updates reactively. Contact details / add-contact buttons
  open the Odoo webclient contact view in an external browser tab from the
  phone shell.
- Calls left in `calling` when the shell closes or crashes are closed by
  `voip.call.reconcile_stale_calls()` (on phone-page load for the user and by a
  one-minute cron): unanswered incoming calls become `missed`, unconnected
  outgoing calls become `aborted`. A terminated SIP session while still
  `calling` is marked the same way client-side.

## How it works — Odoo side

1. **Select an identity**  
   Before dialing, the user picks a caller identity from the softphone dropdown. Identities are filtered by user, CRM team, and company.

2. **Validation & normalisation**  
   The module validates that the user is allowed to use the chosen identity. The dialed number is normalised to E.164 using the identity’s country (e.g. `09 123 4567` → `+6491234567` for NZ).

3. **SIP header injection**  
   When the call is placed, the identity is injected as an extra SIP header on the outbound `INVITE`.  
   *Default header name:* `X-Outbound-CallerID`  
   *Default value:* the identity’s E.164 phone number (configurable in **Settings → VoIP**).

4. **Audit logging**  
   Every call logs the selected identity, resolved number, dialed number, and SIP header used.

## How it works — Asterisk/FreePBX side

The FreePBX server runs a custom dialplan in `/etc/asterisk/extensions_custom.conf` that intercepts trunk calls before they leave the system.

### Dialplan macros

```asterisk
[macro-dialout-trunk-predial-hook]
exten => s,1,Log(NOTICE,=== Caller Identity Predial Hook ===)
same => n,Set(ODOO_CID=${PJSIP_HEADER(read,X-Outbound-CallerID)})
same => n,ExecIf($[${LEN(${ODOO_CID})} > 0]?Set(CALLERID(num)=${ODOO_CID}))
same => n,ExecIf($[${LEN(${ODOO_CID})} > 0]?Set(CALLERID(ani)=${ODOO_CID}))
same => n,ExecIf($[${LEN(${ODOO_CID})} > 0]?Set(DIAL_TRUNK_OPTIONS=${DIAL_TRUNK_OPTIONS}b(macro-outbound-cid-override^s^1(${ODOO_CID}))))
same => n,Return()

[macro-outbound-cid-override]
exten => s,1,Log(NOTICE,Adding P-Asserted-Identity on outbound trunk: ${ARG1})
same => n,Set(PJSIP_HEADER(add,P-Asserted-Identity)=<sip:${ARG1:1}@sip.telnyx.com>)
same => n,Return()
```

### Step-by-step on the PBX

1. **Read the header**  
   `PJSIP_HEADER(read,X-Outbound-CallerID)` reads the custom header from the inbound PJSIP channel sent by Odoo and stores it in `${ODOO_CID}`.

2. **Override caller ID**  
   If the header is present, both `CALLERID(num)` and `CALLERID(ani)` are set to the received number. This ensures the trunk uses the requested DID as the outbound caller ID.

3. **Add P-Asserted-Identity**  
   The `DIAL_TRUNK_OPTIONS` flag triggers a post-answer macro that adds a `P-Asserted-Identity` header on the outbound leg. The macro strips the leading `+` and formats the value as `<sip:NUMBER@sip.telnyx.com>`, which is required by the upstream SIP provider.

4. **Fallback**  
   If no `X-Outbound-CallerID` header is received, FreePBX leaves the caller ID unchanged and uses the extension’s default outbound CID.

## Configuration

Go to **Settings → VoIP → Caller Identity** to change:

* SIP header name (default: `X-Outbound-CallerID`)
* SIP header format (`number_only`, `number_and_label`, `sip_uri`)
* Fallback behaviour when no identity is selected
* System default caller identity

Caller identities themselves are managed under **VoIP → Caller Identities**.
Phone machine registrations (machine ID → user/extension) are under
**Phone → Phone Machines**.
