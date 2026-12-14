{
// Where each form sends people. Fill these in once the newsletter account exists.
// Each is a URL; the visitor's email is added as ?email=... (beehiiv subscribe pages accept this).
// Left empty, the form shows a friendly "launching soon" note and stores nothing.
const SIGNUP = {
  free: 'https://erics-newsletter-b84245.beehiiv.com/subscribe',
  pro: 'https://erics-newsletter-b84245.beehiiv.com/subscribe'
};

const ok = e => /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(e);

for (const f of document.querySelectorAll('form.signup')) {
  f.addEventListener('submit', ev => {
    ev.preventDefault();
    const input = f.querySelector('input[type=email]');
    const msg = f.nextElementSibling;
    const email = input.value.trim();
    if (!ok(email)) { msg.textContent = 'Please enter a valid email address.'; input.focus(); return; }
    const url = SIGNUP[f.dataset.list];
    if (url) {
      const u = new URL(url);
      u.searchParams.set('email', email);
      window.location.href = u.toString();
      return;
    }
    msg.textContent = f.dataset.list === 'pro'
      ? "Thanks! The waitlist opens with launch. Email hello@intheworksnews.com and we'll save you a spot."
      : "Thanks! The first issue is almost ready. Email hello@intheworksnews.com and we'll add you.";
  });
}

const yr = document.getElementById('yr');
if (yr) yr.textContent = new Date().getFullYear();
}
