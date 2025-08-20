import firebase_admin
from firebase_admin import credentials

# Initialize Firebase Admin SDK
cred = credentials.Certificate("serviceAccountKey.json")  # Download dari Firebase Console
firebase_admin.initialize_app(cred)