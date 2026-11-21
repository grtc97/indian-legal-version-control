# Firebase Hosting front door

Intentionally empty apart from this note. Firebase Hosting serves no static files for this app: `firebase.json`
rewrites every path to the Cloud Run service `lexdiff` (asia-south1), which serves both the API and the React build.
The Cloud Run URL keeps working on its own.

Set up or refresh the routing with `./deploy/setup_hosting.sh <PROJECT_ID>` (uses your gcloud login, no Firebase CLI
needed), or with the Firebase CLI: `firebase deploy --only hosting --project <PROJECT_ID>`.
