// Static checks for MobileOtpScreen native OTP flow (no network, no SMS)
const fs=require('fs');const p='/app/mobile/src/screens/auth/MobileOtpScreen.js';const s=fs.readFileSync(p,'utf8');
const fn=eval('('+s.match(/function normalizeIndianMobile[\s\S]*?\n}/)[0]+')');
const cases={'9876543210':'+919876543210','+91 98765 43210':'+919876543210','919876543210':'+919876543210','09876543210':'+919876543210','12345':null,'':null};
let fail=0;for(const[k,v]of Object.entries(cases)){const r=fn(k);console.log(r===v?'PASS':'FAIL',JSON.stringify(k),'->',r);if(r!==v)fail++;}
for(const bad of [/WebView/,/widget/i,/msg91/i,/ReactNativeWebView/,/dev.?otp/i,/simulat/i,/otp-provider/i]){const h=bad.test(s);console.log(h?'FAIL':'PASS','no',bad);if(h)fail++;}
// edit-number bug: requestOtp prefers stale `mobile` state over newly typed phoneInput
const stale=/const normalized = mobile \|\| normalizeIndianMobile\(phoneInput\)/.test(s)&&!/setMobile\(""\)/.test(s);
console.log(stale?'FAIL':'PASS','edit-number resets stored mobile');if(stale)fail++;
process.exit(fail?1:0);
