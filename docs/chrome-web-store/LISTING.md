# Chrome Web Store: what to type in each field

**Name:** GovShield: AI Privacy Firewall (Local)
**Category:** Productivity (or Developer Tools)
**Language:** English (add Arabic later)
**Visibility:** Unlisted (anyone with the link). Best for a pilot; change to Public later.

## Short description (132 chars max)
Masks names, IDs, phones and secrets before they reach ChatGPT, and restores them in the reply. Runs locally.

## Detailed description
GovShield protects what you share with AI chat. Before a message or file leaves your browser, the extension asks
the GovShield service on YOUR computer to replace sensitive data (names, phone numbers, national IDs, emails,
card numbers, passwords and keys) with placeholders. ChatGPT only sees the placeholders. When the answer comes
back, GovShield puts the real values back so you read a normal reply.

- Works on typed messages and on uploaded files (text, Office files, PDFs and images with OCR).
- Restores real values in files that ChatGPT generates (CSV, Excel, Word, PowerPoint).
- Nothing is sent to our servers. There are none. Everything runs on your computer.
- Fail closed: if something cannot be checked, it is blocked instead of sent.

IMPORTANT: this extension needs the free GovShield service running on the same computer (Windows).
Without it the extension cannot work and will block sending. Test with fake data first.

## Single purpose
Mask sensitive data in ChatGPT messages and files before they are sent, and restore it in replies.

## Permission justifications (paste in the "Privacy practices" tab)
- storage: stores the local service token (local storage) and the placeholder maps (session storage, memory only).
- Host permission http://127.0.0.1/*: the extension talks only to the GovShield service on the user's own computer.
- Host permission https://*.oaiusercontent.com/*: downloads files that ChatGPT generated, so real values can be restored in them.
- Content scripts on https://chatgpt.com/*: the page script wraps fetch/XHR/WebSocket of the page to mask outgoing
  messages and uploads and to restore replies. The isolated script relays messages to the extension.
- Remote code: No. All code is in the package.

## Data usage disclosures (tick)
- Collects: personally identifiable information, authentication information (the local token), website content (messages/files on chatgpt.com).
- All three: used only to provide the single purpose; processed on the user's device; not sold; not used for unrelated
  purposes; not used for creditworthiness or lending.
- Privacy policy URL: https://github.com/Ganna-Eslam/govshield/blob/main/docs/chrome-web-store/PRIVACY.md

## Test instructions for the reviewers (paste in "Test instructions")
The extension needs the GovShield service on the same Windows PC. Download GovShield-Setup.exe from <ADD YOUR PRIVATE
LINK>, install it, start GovShield from the desktop shortcut (it prints and copies a token), paste the token in the
extension settings (click the extension icon), open a new chat on chatgpt.com and send:
   Add omnia magdy 01234567890
In the browser Network tab the request shows placeholders instead of the name and number, and the chat shows the
original values. Use fake data only.

## Images you need
- 1 to 5 screenshots, 1280x800 (or 640x400): the settings page; a chat showing the reply with real values; the Network
  payload with placeholders (fake data only).
- Small promo tile 440x280 (required).
- Icon 128x128 (already in the package).
