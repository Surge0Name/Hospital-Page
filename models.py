from sqlalchemy import Column, Integer, String, Date, DateTime
from database import Base
from passlib.context import CryptContext
import datetime


pwd_context = CryptContext(schemes=['bcrypt'], deprecated = 'auto')


class Users(Base):
    __tablename__ = 'users'

    id = Column(Integer,primary_key=True, index=True)
    firebase_uid = Column(String, unique=True, index=True)
    email = Column(String, unique=True, index=True)
    role = Column(String, default='admin')
    created_at = Column(DateTime, default=datetime.datetime.utcnow)    

class Patient(Base):
    __tablename__ = 'patients'

    id = Column(Integer, primary_key=True, index = True)
    nama = Column(String, index=True)
    tanggal_lahir = Column(Date)
    tanggal_kunjungan = Column(Date)
    diagnosis = Column(String)
    tindakan = Column(String)
    dokter = Column(String)