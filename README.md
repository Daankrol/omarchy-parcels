# Parcels for Omarchy

Your PostNL, DHL, GLS, UPS and DPD parcels in the Omarchy bar. Tracking codes
are picked up from shipping emails by themselves, so a parcel shows up in the
bar the moment the shop mails you its Track & Trace code.

![The Parcels popup](preview.png)

- **Bar**: a parcel icon with the number of parcels on the way. It turns into a
  fast truck in your accent colour when one is out for delivery, and the
  urgent colour when one needs attention.
- **Popup** (left click): every parcel with carrier, status and delivery window
  ("today 14:00–16:30"). Click a parcel for its timeline, a link to the
  carrier's page, and remove. Add a code by hand at the bottom.
- **Middle click** checks mail and carriers now; **right click** opens the
  first parcel at its carrier.
- **Notifications** when a parcel is found in your mail, is out for delivery,
  ready for pickup, delivered, or has a problem.
- Follows the Omarchy theme and language (English and Dutch included).

| Carrier | Status in the bar | How |
|---|---|---|
| PostNL | yes | public Track & Trace, needs your postcode |
| DHL (Parcel / eCommerce NL) | yes | public Track & Trace |
| GLS Netherlands | yes | public Track & Trace, needs your postcode |
| FedEx, UPS | yes, with your own free API key | official FedEx / UPS tracking APIs, see below |
| DPD, DHL Express, Amazon, others | with a 17TRACK key | otherwise status from the shipping mails, a link, and *Mark delivered* |

Everything follows Omarchy's language (Setup > Region > Language): the
popup, notifications and the carriers' own status texts are English, or Dutch
when Omarchy is set to Dutch. Parcels already delivered keep the text they
were saved with.

## Install

```bash
omarchy plugin add https://github.com/Daankrol/omarchy-parcels.git --enable
ln -s ~/.config/omarchy/plugins/daankrol.parcels/bin/parcels ~/.local/bin/parcels
parcels config --postcode 1234AB          # your delivery postcode
parcels config --add-postcode 5678CD      # optional: work, family, ... (tried after home)
parcels timer install                      # check mail and carriers every 20 minutes
```

The command-line tool needs only Python 3 and `secret-tool` (libsecret), both
on a stock Omarchy install.

## Mail accounts

`parcels` reads new mail over IMAP (read-only: it never marks, moves or
deletes anything) and looks for carrier tracking links and codes. Passwords
and tokens are kept in your login keyring, never in a file.

### iCloud

Create an app-specific password at [account.apple.com](https://account.apple.com)
→ Sign-In and Security → App-Specific Passwords, then:

```bash
parcels account add you@icloud.com     # paste the app-specific password when asked
parcels scan-mail --dry-run            # see what it would add, change nothing
```

### Hotmail and Outlook.com

Microsoft no longer lets IMAP clients sign in with a password or app password
on personal accounts; it needs OAuth. Two ways:

1. **Forward shipping mail** (simplest). In Outlook.com → Settings → Mail →
   Rules, add a rule that forwards mail whose subject or body contains words
   like *verzonden*, *onderweg*, *Track & Trace*, *shipped* to your iCloud
   address. `parcels` then finds those codes in iCloud.
2. **Sign in with OAuth.** Register your own app (free): in
   [entra.microsoft.com](https://entra.microsoft.com) → App registrations →
   New registration, choose *Personal Microsoft accounts only*, then under
   Authentication turn on *Allow public client flows*. Copy the
   *Application (client) ID* and run:

   ```bash
   parcels account add you@hotmail.com --microsoft-client-id <application-id>
   ```

   It prints a code to enter at microsoft.com/link; after that it refreshes
   its token by itself.

### Other providers

```bash
parcels account add you@example.com --host imap.example.com --folder INBOX --folder Shop
```

## 17TRACK: every other carrier with one key

[17TRACK](https://api.17track.net) follows FedEx, UPS, DPD, DHL Express,
Amazon and about 3,000 more. A new account gets 200 tracking numbers free
(one-time); each parcel uses one, once, when it is first looked up. To make
them last, `parcels` uses 17TRACK only for carriers without a free lookup
(PostNL, DHL and GLS never use it), and only for parcels from the last 30 days
that are still on their way.

Sign up at [api.17track.net](https://api.17track.net), copy the *Security
Key* from Settings, then:

```bash
parcels api add 17track     # paste the key (hidden); shows how many numbers are left
```

## FedEx and UPS

With a 17TRACK key you don't need this. Their websites block scripted
lookups, but both have an official tracking API
that is free to use with your own key. Without a key, FedEx and UPS parcels
get their status from the shipping mails instead.

**FedEx**: sign in at [developer.fedex.com](https://developer.fedex.com),
create an organization, then a project with only the *Track API*. Production
keys need a FedEx account number linked to the organization (open one at
fedex.com if you don't have one). Then:

```bash
parcels api add fedex      # API key, then secret key (hidden)
```

**UPS**: sign in at [developer.ups.com](https://developer.ups.com) with a
ups.com login, *Create Application*, add the *Tracking* product, and copy the
client ID and secret. UPS may ask for a UPS account number to link. Then:

```bash
parcels api add ups
```

Keys live in your login keyring (`parcels api list`, `parcels api remove ups`).

## Command line

```
parcels add <code> [label] [--carrier postnl|dhl|gls|ups|dpd|...] [--postcode 1234AB]
parcels remove <code>              # also stops it being re-added from mail
parcels postcode <code> <1234AB>   # where one parcel is going, if guessing failed
parcels rename <code> <label>
parcels delivered <code>           # you saw it arrive (carriers we can't look up)
parcels list [--json]
parcels sync                       # scan mail, then refresh tracking
parcels refresh                    # refresh tracking only
parcels scan-mail [--dry-run] [--days 30]
parcels extract mail.eml           # which codes a saved mail would add
parcels config [--postcode] [--country] [--keep-delivered-days N] [--notify on|off]
parcels account add|remove|list
parcels timer install|remove [--minutes 20]
```

Bind a key to the popup in `~/.config/hypr/bindings.lua`:

```lua
o.bind("SUPER + CTRL + P", "Parcels", "omarchy-shell daankrol.parcels toggle")
```

## Parcels to other addresses

PostNL and GLS show a parcel only with the postcode it is going to. For each
parcel `parcels` tries, in order: the postcode in the mail's tracking link,
your home postcode, your extra postcodes (`--add-postcode`), and the postcodes
the shipping mail mentions (a delivery address, say). The first that works is
remembered for that parcel. If none does, `parcels postcode <code> <1234AB>`.

## Files

| What | Where |
|---|---|
| Settings and account list (no secrets) | `~/.config/omarchy-parcels/config.json` |
| Parcels, read by the widget | `~/.local/state/omarchy-parcels/parcels.json` |
| Where each mailbox was last read | `~/.local/state/omarchy-parcels/mail.json` |
| Passwords and tokens | login keyring, service `omarchy-parcels` |
| Background timer | `~/.config/systemd/user/omarchy-parcels.{service,timer}` |

The last 10 delivered parcels stay visible under "Recently delivered" (`parcels config --history N`).

## Privacy

Network traffic goes only to your IMAP server (plus Microsoft's sign-in
endpoint for a Hotmail/Outlook.com account) and to the tracking services:
the carriers' own endpoints (`jouw.postnl.nl`, `api-gw.dhlparcel.nl`,
`apm.gls.nl`) with the tracking code and your postcode, and, only once you
add a key for them, the FedEx and UPS APIs and 17TRACK with the tracking
code. Nothing else leaves your machine; links to carrier pages open in your
browser only when you click them.
The widget treats everything from carriers and mail as untrusted plain text.

## Remove

```bash
parcels timer remove                        # stop the background timer
parcels account list                        # then, for each account:
parcels account remove <email>              # forgets it and its keyring entry
omarchy plugin remove daankrol.parcels
rm -f ~/.local/bin/parcels
rm -rf ~/.config/omarchy-parcels ~/.local/state/omarchy-parcels
```

FedEx/UPS/17TRACK keys you added go with `parcels api remove <name>` before
removing the plugin.

## Development

```bash
python3 -I tests/test_parcels.py      # extraction and carrier parsing, offline
node tests/model.test.js              # the widget's data handling
omarchy agent look plugin . --set "preview=$(jq -c . tests/preview.json)"
```

The carrier endpoints are unofficial and can change; if a carrier stops
answering, `parcels refresh` shows its error next to the parcel.

## License

MIT
