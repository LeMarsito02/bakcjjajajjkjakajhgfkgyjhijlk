from django.shortcuts import render
from django.contrib.auth.models import User
from django.contrib.auth.hashers import make_password
from django.contrib.auth import authenticate
from rest_framework import status
from rest_framework.response import Response
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework_simplejwt.tokens import RefreshToken
from .models import Profile, Universidad
import re, whois, requests, threading, pyotp, base64, qrcode
from io import BytesIO
from urllib.parse import urlparse
from datetime import datetime, date


# ======================================================
# 🔍 FUNCIÓN: Detección automática de universidad
# ======================================================
def get_universidad_from_email(email: str) -> Universidad:
    """
    Detecta o crea una Universidad real a partir del dominio del correo.
    Usa WHOIS y metaetiquetas del sitio web real.
    Si no se encuentra nada, guarda el dominio como nombre.
    """
    dominio = email.split('@')[-1].lower().strip()
    dominio = re.sub(r'^(estudiantes?|alumnos?|mail|correo|profesores?|academico|campus)\.', '', dominio)

    # 1️⃣ Buscar si ya existe
    universidad = Universidad.objects.filter(dominio=dominio).first()
    if universidad:
        return universidad

    nombre = None
    fuente = None

    # 2️⃣ WHOIS
    try:
        info = whois.whois(dominio)
        org = str(info.get("org") or info.get("name") or "").strip()
        if any(p in org.lower() for p in ["universidad", "instituto", "corporación", "politécnico", "college", "servicio"]):
            nombre = org.title()
            fuente = "whois"
    except Exception:
        pass

    # 3️⃣ Lectura del sitio web
    if not nombre:
        posibles_urls = [
            f"https://{dominio}",
            f"http://{dominio}",
            f"https://www.{dominio}",
            f"http://www.{dominio}"
        ]
        for url in posibles_urls:
            try:
                resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=6)
                if resp.status_code == 200:
                    html = resp.text

                    # Buscar meta og:site_name
                    meta = re.search(r'<meta[^>]+property=["\']og:site_name["\'][^>]+content=["\']([^"\']+)["\']', html, re.IGNORECASE)
                    if meta:
                        nombre = meta.group(1).strip()
                        fuente = "sitio_web"
                        break

                    # Buscar <title>
                    title = re.search(r'<title[^>]*>(.*?)</title>', html, re.IGNORECASE | re.DOTALL)
                    if title:
                        t = title.group(1).strip()
                        if any(p in t.lower() for p in ["universidad", "instituto", "corporación", "politécnico", "college"]):
                            nombre = re.sub(r'\s*\|\s*.*', '', t).title()
                            fuente = "sitio_web"
                            break
            except Exception:
                continue

    # 4️⃣ Si no se encontró nada
    if not nombre:
        nombre = dominio
        fuente = "desconocido"

    universidad, _ = Universidad.objects.get_or_create(
        dominio=dominio,
        defaults={"nombre": nombre, "fuente": fuente}
    )

    # Actualizar si existía sin nombre
    if not universidad.nombre:
        universidad.nombre = nombre
        universidad.fuente = fuente
        universidad.save()

    return universidad


# ======================================================
# 🧠 Detección de universidad en segundo plano
# ======================================================
def detectar_universidad_en_segundo_plano(user_id, email):
    try:
        user = User.objects.filter(id=user_id).first()
        if not user:
            return
        universidad = get_universidad_from_email(email)
        profile = user.profile
        profile.universidad = universidad
        profile.save()
    except Exception as e:
        print("⚠️ Error detectando universidad:", e)


# ======================================================
# 🧾 Registro de usuario
# ======================================================
@api_view(['POST'])
def register_user(request):
    """
    Crea un nuevo usuario y su perfil asociado, detectando automáticamente la universidad.
    """
    try:
        username = request.data.get('username')
        first_name = request.data.get('first_name')
        last_name = request.data.get('last_name')
        email = request.data.get('email')
        password = request.data.get('password')
        fecha_nacimiento = request.data.get('fecha_nacimiento')

        # 🚨 Validaciones
        if not all([username, first_name, last_name, email, password, fecha_nacimiento]):
            return Response({'error': 'Todos los campos son requeridos'}, status=status.HTTP_400_BAD_REQUEST)

        if User.objects.filter(username=username).exists():
            return Response({'error': 'Ese usuario ya existe'}, status=status.HTTP_400_BAD_REQUEST)

        if User.objects.filter(email=email).exists():
            return Response({'error': 'Ya existe una cuenta con ese correo'}, status=status.HTTP_400_BAD_REQUEST)

        # 🗓️ Validar edad mínima (13 años)
        try:
            nacimiento = datetime.strptime(fecha_nacimiento, "%Y-%m-%d").date()
            edad = (date.today() - nacimiento).days // 365
            if edad < 13:
                return Response({'error': 'Debes tener al menos 13 años para registrarte'}, status=status.HTTP_400_BAD_REQUEST)
        except ValueError:
            return Response({'error': 'Formato de fecha inválido (usa YYYY-MM-DD)'}, status=status.HTTP_400_BAD_REQUEST)

        # 👤 Crear usuario base
        user = User.objects.create(
            username=username,
            first_name=first_name,
            last_name=last_name,
            email=email,
            password=make_password(password)
        )

        # 🧩 Crear perfil asociado
        profile = Profile.objects.create(
            user=user,
            fecha_nacimiento=fecha_nacimiento,
        )

        # 🧵 Iniciar detección en segundo plano
        threading.Thread(target=detectar_universidad_en_segundo_plano, args=(user.id, email)).start()

        return Response({
            'message': 'Usuario creado con éxito 🥳',
            'user': {
                'username': user.username,
                'email': user.email,
                'first_name': user.first_name,
                'last_name': user.last_name,
            },
            'profile': {
                'fecha_nacimiento': str(profile.fecha_nacimiento),
                'rol': profile.rol,
                'plan': profile.plan,
            }
        }, status=status.HTTP_201_CREATED)

    except Exception as e:
        print("❌ Error en register_user:", e)
        return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


# ======================================================
# 🔐 Login con JWT
# ======================================================
@api_view(['POST'])
def login_user(request):
    username = request.data.get('username')
    password = request.data.get('password')

    user = authenticate(username=username, password=password)
    if user is None:
        return Response({'error': 'Credenciales inválidas'}, status=401)

    refresh = RefreshToken.for_user(user)

    return Response({
        'refresh': str(refresh),
        'access': str(refresh.access_token),
        'username': user.username,
        'email': user.email,
        'rol': user.profile.rol,
        'plan': user.profile.plan
    })


# ======================================================
# 👤 Obtener perfil
# ======================================================
@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_profile(request):
    user = request.user
    profile = user.profile
    return Response({
        "username": user.username,
        "nombre": f"{user.first_name} {user.last_name}",
        "email": user.email,
        "rol": profile.rol,
        "plan": profile.plan,
        "universidad": profile.universidad.nombre if profile.universidad else None,
        "carrera": profile.carrera,
        "descripcion": profile.descripcion,
        "foto_perfil": profile.foto_perfil.url if profile.foto_perfil else None
    })


# ======================================================
# 🛠️ Actualizar perfil
# ======================================================
@api_view(['PUT'])
@permission_classes([IsAuthenticated])
def update_profile(request):
    user = request.user
    profile = user.profile

    user.first_name = request.data.get('first_name', user.first_name)
    user.last_name = request.data.get('last_name', user.last_name)
    user.email = request.data.get('email', user.email)
    user.save()

    profile.carrera = request.data.get('carrera', profile.carrera)
    profile.semestre = request.data.get('semestre', profile.semestre)
    profile.descripcion = request.data.get('descripcion', profile.descripcion)
    if 'foto_perfil' in request.FILES:
        profile.foto_perfil = request.FILES['foto_perfil']
    profile.save()

    return Response({'message': 'Perfil actualizado con éxito 😎'})


# ======================================================
# 🔑 Habilitar 2FA
# ======================================================
@api_view(['POST'])
@permission_classes([IsAuthenticated])
def enable_2fa(request):
    profile = request.user.profile

    # Generar secreto si no existe
    if not profile.otp_secret:
        profile.otp_secret = pyotp.random_base32()
        profile.save()

    totp = pyotp.TOTP(profile.otp_secret)
    uri = totp.provisioning_uri(name=profile.user.username, issuer_name="LeMarTek Cloud")

    # Generar QR en base64
    qr = qrcode.make(uri)
    buffer = BytesIO()
    qr.save(buffer, format="PNG")
    qr_b64 = base64.b64encode(buffer.getvalue()).decode()

    profile.is_2fa_enabled = True
    profile.save()

    return Response({
        "qr_code_base64": qr_b64,
        "otp_uri": uri
    })
