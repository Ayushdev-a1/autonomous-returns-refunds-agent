# Returns and refunds portal

Use Node.js 20.9 or later. Start the FastAPI server and provision your tenant memberships before signing in.

```sh
npm ci
ARR_API_ORIGIN=http://127.0.0.1:8000 npm run dev
```

Open http://localhost:3000. The sign-in form accepts a workspace tenant slug and a provisioning username and password. A browser session holds the bearer token in memory and ends on sign-out, refresh or token expiry. Next.js proxies API calls from the portal origin to `ARR_API_ORIGIN` and sends a no-store response directive.

Customers can view their orders, request returns, check refunds and prepare drafts with Support. Agents can request returns. Approvers can record decisions from Returns and finance users can queue refunds. The backend authorizes every action. Approval recording and refund execution use distinct steps. Historical synthetic records display a demonstration label.

The origin is read when Next.js evaluates its configuration. Use the same origin setting for builds and runs in deployed environments.

```sh
npm run typecheck
npm run build
npm audit --omit=dev
```
