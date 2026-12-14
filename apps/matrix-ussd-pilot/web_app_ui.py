from web_ui import esc
import hashlib
from pathlib import Path
def companion(home=False,google_enabled=True):
    intro='<div class="app-intro"><span class="eyebrow">Made for Papua New Guinea</span><h1>Your networks,<br>made simpler.</h1><p>Enquiries, voucher scanning and your activity. One Google account across the web and Android.</p></div>' if home else ''
    markup=intro+'''
<link rel="stylesheet" href="/app-assets/app.css">
<div class="mx-app" id="mx-app">
 <header class="app-header"><div><strong>MxUSSD</strong><small>Your networks, made simpler</small></div><a class="app-download" href="/download">Get Android ↗</a></header>
 <div id="connection" class="connection" role="status" aria-live="polite">Connecting securely…</div>
 <section class="auth-card" id="sign-in" aria-labelledby="welcome-title">
  <span class="tag">Free · Google sign-in required</span><h2 id="welcome-title">Welcome to MxUSSD</h2>
  <p>Use your Google account to keep the same profile across devices.</p>
  <div class="data-notice"><p>Your Google name/email, app usage, device details and scan/top-up diagnostics help run and improve MxUSSD. Voucher PINs and original photos stay in your browser.</p><details><summary>Data and retention</summary><p>Activity: 180 days · profile snapshots: up to 1 year · backups: 30 days. Clearing local data keeps server records. Browser Google sign-in uses this app’s dedicated Firebase project. <a href="/privacy">Read the privacy notice</a>.</p></details></div>
  <label class="consent"><input type="checkbox" id="consent">I agree to the service-data notice.</label>
  <div id="auth-error" class="app-error" role="alert" hidden></div>
  <button id="google-button" class="google-button" disabled><span class="google-g" aria-hidden="true">G</span>Continue with Google</button>
  <button id="retry-connection" class="text-button" hidden>Retry connection</button>
  <p class="small">One Tap appears automatically when Google and your browser allow it. You can always use the Google button.</p>
  <noscript><p>Enable JavaScript to sign in and scan vouchers, or <a href="/download">download the native Android app</a>.</p></noscript>
 </section>
 <div id="workspace" hidden>
  <div class="account-strip"><span id="account-name"></span><span class="tag">Google account</span></div>
  <div id="panel-enquiries" class="app-panel"><h2>Your enquiries</h2><p>Choose your network and the account you want to check.</p>
   <div class="network-pills" role="group" aria-label="Mobile network"><button data-network="digicel" aria-pressed="true">Digicel</button><button data-network="vodafone" aria-pressed="false">Vodafone</button><button data-network="telikom" aria-pressed="false">Telikom</button></div>
   <div class="chat-card"><span class="chat-icon" aria-hidden="true">↗</span><h3>Check your account</h3><label for="enquiry-type">What would you like to check?</label><select id="enquiry-type"><option value="airtime">Main credit</option><option value="bundles">Data and bundles</option><option value="number" hidden>My mobile number</option></select><p id="enquiry-description" aria-live="polite">Check prepaid credit on your selected SIM.</p><button class="app-primary" id="enquire">Open phone dialler</button></div>
   <div class="capability">On a phone, open the dialler, select the correct SIM and send there. On a computer, scan the private QR code with your phone. Carrier responses cannot be read by this browser. The Android app handles these steps directly.</div>
  </div>
  <div id="panel-topup" class="app-panel" hidden><h2>Scan & top up</h2><p>Choose the voucher’s network, then scan or enter its number.</p>
   <label for="voucher-network">Voucher network</label><select id="voucher-network"><option value="digicel">Digicel · 13 digits</option><option value="vodafone">Vodafone · 15 digits</option><option value="bmobile">bmobile TopKad · 12–20 digits</option></select>
   <div class="scan-actions"><label class="app-secondary file-button">Take photo<input id="camera" type="file" accept="image/*" capture="environment"></label><label class="app-secondary file-button">Upload image<input id="upload" type="file" accept="image/*"></label></div>
   <div id="scan-progress" role="status" aria-live="polite"></div><div id="candidates"></div>
   <label for="pin">Voucher number</label><input id="pin" inputmode="numeric" autocomplete="off" spellcheck="false" maxlength="30" placeholder="Scan or enter the digits">
   <p id="pin-state" class="small" aria-live="polite">Enter all 13 digits.</p><button id="topup" class="app-primary" disabled>Top up on phone</button>

   <div class="capability">A complete number is filled automatically. On a phone, tap Top up to open the dialler, then confirm the SIM and send. On a computer, scan the private QR code with your phone. Your PIN and image never go to the MxUSSD server.</div>
  </div>
  <div id="panel-history" class="app-panel" hidden><h2>Your history</h2><p>Recent activity for this app profile and actions on this browser.</p><label for="history-search">Search history</label><input id="history-search" type="search" placeholder="Search network or outcome"><div id="history-list"></div><button class="app-secondary" id="refresh-history">Refresh service activity</button><button class="text-button" id="clear-history">Clear this browser’s history</button><p class="small">Clearing here keeps administrator records and backups.</p></div>
  <div id="panel-settings" class="app-panel" hidden><h2>Your settings</h2><div class="chat-card"><h3>Google profile</h3><p id="profile-summary"></p><label for="phone">Mobile number (optional)</label><input id="phone" type="tel" autocomplete="tel"><button id="save-profile" class="app-primary">Save mobile number</button></div><div class="actions settings-links"><a href="/privacy">Privacy notice</a><a href="/help">Help & contact</a><a href="mailto:admin@matrixpng.net?subject=MxUSSD%20account%20data%20review">Request data review</a></div><button id="sign-out" class="app-secondary">Sign out & clear local data</button><p class="small">This removes your local profile, visible history and queued browser activity. Minimal duplicate-voucher fingerprints remain. Server records stay with the administrator.</p></div>
   <section id="phone-handoff" class="phone-handoff" aria-labelledby="handoff-title" hidden><h3 id="handoff-title">Continue on your phone</h3><p>Scan this private QR code with your phone camera. Open the phone action, select the correct SIM and send. Some cameras do not support USSD links; use Copy command or the Android app if needed.</p><canvas id="handoff-qr" aria-label="Private phone command QR code"></canvas><p class="small">This code contains your voucher. Keep it private. It is removed from this screen after two minutes; a saved image still contains the command.</p><div class="actions"><button id="copy-command" class="app-secondary">Copy command</button><button id="close-handoff" class="text-button">Hide code</button></div></section>
  <nav class="app-tabs" aria-label="App navigation"><button data-tab="enquiries" aria-current="page">Enquiries</button><button data-tab="topup">Top up</button><button data-tab="history">History</button><button data-tab="settings">Settings</button></nav>
 </div>
</div>
<script src="/app-assets/policy.js" defer></script>
<script src="/app-assets/app.js" defer></script>
'''

    if not google_enabled:
        markup=markup.replace('One Google account across the web and Android.','No account needed. Use the web companion or native Android app.').replace('Free · Google sign-in required','Free · No Google sign-in required').replace('Use your Google account to keep the same profile across devices.','Continue with a device profile. No Google account or password is needed.').replace('Your Google name/email, app usage, device details and scan/top-up diagnostics','Your optional profile details, app usage, device details and scan/top-up diagnostics').replace('Browser Google sign-in uses this app’s dedicated Firebase project.','Google sign-in is temporarily disabled.').replace('<span class="google-g" aria-hidden="true">G</span>Continue with Google','Continue').replace('One Tap appears automatically when Google and your browser allow it. You can always use the Google button.','Enquiries and voucher scanning work without a Google account.').replace('Google account</span>','App profile</span>').replace('<h3>Google profile</h3>','<h3>App profile</h3>').replace('Sign out & clear local data','Clear local profile & history')
    for name in ('app.css','policy.js','app.js'):
        version=hashlib.sha256((Path(__file__).parent/'assets'/name).read_bytes()).hexdigest()[:12]
        markup=markup.replace('/app-assets/'+name, '/app-assets/'+name+'?v='+version)
    return markup
