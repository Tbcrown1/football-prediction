# Firebase deployment notes

The repository contains a Hosting configuration, but deployment has not been run.

Before deployment:
1. Create or select a Firebase project and enable billing if required by the chosen backend services.
2. Install Firebase CLI and authenticate as an account authorized for that project.
3. Add the project ID to a local, uncommitted `.firebaserc` or pass it explicitly to the CLI.
4. Build the frontend from `apps/web`.
5. Deploy Hosting and Firestore rules only after reviewing the target project and rules.

Example after project setup:

```bash
firebase use --add
cd apps/web && npm install && npm run build
cd ../..
firebase deploy --only hosting,firestore:rules
```

Do not put service-account JSON or API secrets in this repository. The FastAPI service is not deployed by Firebase Hosting alone; deploy it separately to Cloud Run and configure the API URL.
