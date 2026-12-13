# In the Works: intheworksnews.com

Static landing site for the In the Works Lehi newsletter. Everything served lives in `public/`.
Cloudflare Workers Builds deploys every push to `main` (config in `wrangler.jsonc`).

- `public/index.html`: home page (signup, what you get, sample, about, Zoned waitlist, contact)
- `public/sample.html`: full sample issue
- `public/privacy.html`: privacy policy
- `public/site.css`, `public/site.js`: styles and signup-form logic (signup URLs set in `SIGNUP` at the top of site.js)
