# Chrome Web Store: what to type in each field

**Name:** GovShield: AI Privacy Firewall (Local)
**Category:** Productivity
**Language:** English
**Visibility:** Unlisted (anyone with the link). Best for a pilot; change to Public later.

## Short description (132 chars max)
Masks sensitive data before it reaches ChatGPT, Gemini and Claude; restores it in replies. Needs the GovShield service on your PC.

## Detailed description
GovShield protects what you share with AI chat. Before a message or file leaves your browser, the extension asks
the GovShield service on YOUR computer to replace sensitive data (names, phone numbers, national IDs, emails,
card numbers, passwords and keys) with placeholders. The AI site only sees the placeholders. When the answer
comes back, GovShield puts the real values back so you read a normal reply.

- Works on typed messages and on uploaded files (text, Office files, spreadsheets, PDFs and images with OCR).
- ChatGPT, Gemini and Claude: messages and files are masked; real values are restored in the reply.
- Copilot, Perplexity and DeepSeek: files are masked before upload.
- Tables: ask for analysis and the code runs on your computer, on the real table, in a locked-down process.
- Showing the original values on screen needs a PIN that you set once at install.
- Nothing is sent to our servers. There are none. Everything runs on your computer.
- Fail closed: if something cannot be checked, it is blocked instead of sent.

IMPORTANT: this extension needs the free GovShield service running on the same computer (Windows). Without it the
extension cannot work and will block sending. Test with fake data first.

## Single purpose
Mask sensitive data in messages and files sent to AI chat sites before they are sent, and restore it in the replies.

## Permission justifications (paste in the "Privacy practices" tab)
- storage: stores the local service token and the PIN check value (local storage) and the placeholder maps (session
  storage, memory only).
- webNavigation: detects a tab that opens a .pdf so it can be shown in the GovShield viewer in its masked form.
- Host permission http://127.0.0.1/*: the extension talks only to the GovShield service on the user's own computer.
- Host permission https://*.oaiusercontent.com/*: downloads files that ChatGPT generated, so real values can be
  restored in them.
- Host permissions https://*/*, http://*/* and file:///*: only for the PDF viewer. A PDF opened in the browser (from
  any website or from the computer) is redirected to the GovShield viewer, which fetches that one PDF, has the local
  service mask it, and shows only the masked copy. No other page content is read on those sites.
- Content scripts on chatgpt.com, gemini.google.com, claude.ai, copilot.microsoft.com, www.perplexity.ai and
  chat.deepseek.com: wrap the page's upload and send calls to mask outgoing messages and files and to restore replies.
- Remote code: No. All code is in the package.

## Data usage disclosures (tick)
- Collects: personally identifiable information, authentication information (the local token), website content
  (messages/files on the AI sites).
- All of it: used only to provide the single purpose; processed on the user's device; not sold; not used for unrelated
  purposes; not used for creditworthiness or lending.
- Privacy policy URL: https://github.com/Ganna-Eslam/govshield/blob/main/docs/chrome-web-store/PRIVACY.md

## Test instructions for the reviewers (paste in "Test instructions")
The extension needs the GovShield service on the same Windows PC. Download GovShield-Setup.exe and its two .bin files
from <ADD YOUR PRIVATE LINK>, put them in one folder, run GovShield-Setup.exe, start GovShield from the desktop
shortcut (it prints and copies a token). Click the extension icon: set a PIN (6+ characters, asked once) and paste the
token. Open a new chat on chatgpt.com and send:
   Add omnia magdy 01234567890
In the browser Network tab the request shows placeholders instead of the name and number, and the chat shows the
original values. Use fake data only.

## Images you need
- 1 to 5 screenshots, 1280x800 (or 640x400): the settings page; a chat showing the reply with real values; the Network
  payload with placeholders (fake data only).
- Small promo tile 440x280 (required).
- Icon 128x128 (already in the package).

## Before you upload
- Build the store zip with tools\make_store_zip.ps1 (it removes the "key" field, which the store refuses).
- The store gives the extension a NEW ID. Add it to the service (GOVSHIELD_EXTENSION_IDS, or DEV_EXTENSION_ID list in
  local-service/main.py) and rebuild the installer, otherwise the service rejects the store version.
