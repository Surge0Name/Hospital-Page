from fastapi import FastAPI, Request, Depends, Form, HTTPException, Cookie
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from datetime import date, timedelta, datetime
from sqlalchemy import func, and_, or_
import models
from database import SessionLocal, engine
import firebase_admin
from firebase_admin import auth
from typing import Optional
from jose import JWTError, jwt
import secrets
import requests

import os
from dotenv import load_dotenv

load_dotenv()
SECRET_KEY = os.getenv("SECRET_KEY", "fallback_secret")
ALGORITHM = os.getenv("ALGORITHM", "HS256")
FIREBASE_API_KEY = os.getenv("FIREBASE_API_KEY")

#firebase init
try:
    import firebase_config
except ImportError:
    print('Firebase configuration not found. Please setup Firebase.')

models.Base.metadata.create_all(bind = engine)

app = FastAPI(title="Patient Management System")
app.mount("/static", StaticFiles(directory='static'), name='static')
templates = Jinja2Templates(directory='templates')

#secret key untuk session
SECRET_KEY = secrets.token_hex(32)
ALGORITHM = 'HS256'

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# Dependency untuk mendapatkan current user
def get_current_user(session_token: Optional[str] = Cookie(None)):
    if not session_token:
        return None
    try:
        payload = jwt.decode(session_token, SECRET_KEY, algorithms=[ALGORITHM])
        return payload.get("email")
    except JWTError:
        return None
    

#middleware untuk authententication
@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    # Path yang tidak perlu authentication
    public_paths = ["/login", "/auth/login", "/static"]
    
    if not any(request.url.path.startswith(path) for path in public_paths):
        token = request.cookies.get("session_token")
        if not token:
            return RedirectResponse(url="/login")
        try:
            # Cek validitas token
            jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        except Exception as e:
            print(f"Token invalid: {e}")  # Debug logging
            return RedirectResponse(url="/login")
    
    return await call_next(request)

def check_permission(current_user, required_role):
    # Simple permission check based on user role
    if not current_user:
        return False
    db = SessionLocal()
    user = db.query(models.Users).filter(models.Users.email == current_user).first()
    db.close()
    if user and user.role == required_role:
        return True
    return False

@app.get("/admin/users")
async def admin_users(request: Request, db: Session = Depends(get_db), 
                     current_user: dict = Depends(get_current_user)):
    if not check_permission(current_user, "admin"):
        raise HTTPException(status_code=403, detail="Hanya admin yang bisa akses")
    
    users = db.query(models.Users).all()
    return templates.TemplateResponse("admin_users.html", 
                                    {"request": request, "users": users})
#Rute
@app.get('/', response_class=HTMLResponse)
async def root(request: Request, db: Session = Depends(get_db), current_user: str = Depends(get_current_user)):
    if not current_user:
        return RedirectResponse(url = '/login')
    patients = db.query(models.Patient).all()
    return templates.TemplateResponse('list_patients.html',{'request':request, 'patients': patients,
                                                            'current_user':current_user})

@app.get('/login', response_class=HTMLResponse)
async def loginPage(request:Request):
    return templates.TemplateResponse('login.html', {'request': request})

@app.post('/auth/login')
async def login(request: Request, email: str = Form(...), password: str = Form(...)):
    try:
        # Verify password dengan Firebase REST API
        auth_url = f"https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key={FIREBASE_API_KEY}"        
        auth_data = {
            "email": email,
            "password": password,
            "returnSecureToken": True
        }
        
        response = requests.post(auth_url, json=auth_data)
        result = response.json()
        
        if 'error' in result:
            raise Exception(result['error']['message'])
        
        #Get firebase UID
        firebase_uid = result['localId']
        user_email = result['email']
        
        #check role
        db = SessionLocal()
        user = db.query(models.Users).filter(
            (models.Users.firebase_uid == firebase_uid)|
            (models.Users.email == user_email)
        ).first()

        if not user:
            new_user = models.Users(
                firebase_uid = firebase_uid,
                email=user_email,
                role = 'admin' #default role
            )
            db.add(new_user)
            db.commit()
            user_role = 'admin'
        else:
            user_role=user.role

        # Token JWT untuk session management + role
        token_data = {
            'sub': result['localId'],
            'email': email,
            'role': user_role,
            'exp': datetime.utcnow() + timedelta(hours=24)
        }
        token = jwt.encode(token_data, SECRET_KEY, algorithm=ALGORITHM)

        response = RedirectResponse(url='/', status_code=303)
        response.set_cookie(key='session_token', value=token, httponly=True, max_age=24*60*60)
        return response
        
    except Exception as e:
        return templates.TemplateResponse('login.html',
                                          {'request': request, 'error': f'Login gagal: {str(e)}'})
    
@app.get("/logout")
async def logout():
    response = RedirectResponse(url="/login")
    response.delete_cookie("session_token")
    return response

@app.get("/add-patient", response_class=HTMLResponse)
async def add_patient_page(request: Request, current_user: str = Depends(get_current_user)):
    if not current_user:
        return RedirectResponse(url="/login")
    return templates.TemplateResponse("add_patient.html", {"request": request})

@app.post('/add-patient')
async def add_patient(
    request: Request,
    nama: str = Form(...),
    tanggal_lahir : date = Form(...),
    tanggal_kunjungan : date = Form(...),
    diagnosis : str = Form(...),
    tindakan : str = Form(...),
    dokter : str = Form(...),
    db: Session = Depends(get_db),
    current_user: str = Depends(get_current_user)

):
    if not check_permission(current_user, "dokter"):
        response = RedirectResponse(url = '/dashboard?error=forbidden', status_code=303)
        return response

    
    new_patient = models.Patient(
        nama = nama,
        tanggal_lahir =tanggal_lahir,
        tanggal_kunjungan=tanggal_kunjungan,
        diagnosis=diagnosis,
        tindakan=tindakan,
        dokter=dokter
    )
    db.add(new_patient)
    db.commit()
    return RedirectResponse(url='/', status_code=303)

#rute dashboard
@app.get('/dashboard', response_class=HTMLResponse)
async def dashboard(
    request:Request,
    db: Session = Depends(get_db),
    page: int = 1,
    tanggal: Optional[str]=None,
    nama: Optional[str]=None,
    diagnosis: Optional[str] = None
):  
    session_token = request.cookies.get('session_token')
    current_user = get_current_user(session_token)
    if not current_user:
        return RedirectResponse(url='/login')
    
    #setup pagination
    per_page = 10
    offset = (page -1) * per_page

    #membangun filter querry
    filters = []
    if tanggal:
        filters.append(models.Patient.tanggal_kunjungan == tanggal)
    if nama:
        filters.append(models.Patient.nama.ilike(f'%{nama}%'))
    if diagnosis:
        filters.append(models.Patient.diagnosis.ilike(f'%{diagnosis}%'))
    
    #Get filtered patients
    query = db.query(models.Patient)
    if filters:
        query = query.filter(and_(*filters))
    
    total_patients = query.count()
    patients = query.order_by(models.Patient.tanggal_kunjungan.desc())\
                .offset(offset).limit(per_page).all()
    
    #calulate statistic
    total_pasien = db.query(func.count(models.Patient.id)).scalar()

    today = date.today()
    pasien_hari_ini = db.query(func.count(models.Patient.id))\
                        .filter(models.Patient.tanggal_kunjungan == today)\
                        .scalar() or 0
    
    #diagonosis terbanyak
    diagnosa_terbanyak = db.query(
        models.Patient.diagnosis,
        func.count(models.Patient.id).label('count')
    ).group_by(models.Patient.diagnosis)\
    .first()

    diagnosa_terbanyak = diagnosa_terbanyak[0] if diagnosa_terbanyak else 'TIdak ada data'

    #kalkulasi total page
    total_pages = (total_patients + per_page - 1) // per_page

    return templates.TemplateResponse('dashboard.html', {
        'request': request,
        'patients': patients,
        'total_pasien': total_pasien,
        'pasien_hari_ini': pasien_hari_ini,
        'diagnosa_terbanyak': diagnosa_terbanyak,
        'page': page,
        'total_pages':total_pages,
        'filter_tanggal':tanggal or "",
        "filter_nama": nama or "",
        'filter_diagnosa': diagnosis or ""
    })

@app.get('/edit-patient/{patient_id}', response_class = HTMLResponse)
async def edit_patient_page(request: Request, patient_id: int, db: Session = Depends(get_db), current_user: str = Depends(get_current_user)):
    if not current_user:  # CEK APAKAH USER SUDAH LOGIN
        return RedirectResponse(url="/login")
    
    patient = db.query(models.Patient).filter(models.Patient.id == patient_id).first()
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")
    return templates.TemplateResponse("edit_patient.html", 
                                    {"request": request, "patient": patient})

@app.post("/edit-patient/{patient_id}")
async def edit_patient(
    patient_id: int,
    nama: str = Form(...),
    tanggal_lahir: date = Form(...),
    tanggal_kunjungan: date = Form(...),
    diagnosis: str = Form(...),
    tindakan: str = Form(...),
    dokter: str = Form(...),
    db: Session = Depends(get_db),    
    current_user: str = Depends(get_current_user)
):
    if not current_user:
        return RedirectResponse(url='/login')
    patient = db.query(models.Patient).filter(models.Patient.id == patient_id).first()
    if not patient:
        raise HTTPException(status_code=404, detail='Patient not found')
    
    setattr(patient, 'nama', nama)
    setattr(patient, 'tanggal_lahir', tanggal_lahir)
    setattr(patient, 'tanggal_kunjungan', tanggal_kunjungan)
    setattr(patient, 'diagnosis', diagnosis)
    setattr(patient, 'tindakan', tindakan)
    setattr(patient, 'dokter', dokter)

    db.commit()
    return RedirectResponse(url='/', status_code=303)

@app.get("/delete-patient/{patient_id}")
async def delete_patient(patient_id: int, db: Session = Depends(get_db), current_user: str = Depends(get_current_user)):
    if not current_user:  # CEK APAKAH USER SUDAH LOGIN
        return RedirectResponse(url="/login")
    
    patient = db.query(models.Patient).filter(models.Patient.id == patient_id).first()
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")
    
    db.delete(patient)
    db.commit()
    return RedirectResponse(url="/", status_code=303)

if __name__ == '__main__':
    import uvicorn
    uvicorn.run(app, host='0.0.0.0', port = 8000)