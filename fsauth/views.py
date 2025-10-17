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
import whois
import re
import pyotp
import base64
import qrcode
from io import BytesIO
import requests
import threading

from django.contrib.auth.models import User
from django.contrib.auth.hashers import make_password
from rest_framework.response import Response
from rest_framework.decorators import api_view
from rest_framework import status
import re, whois
from .models import Universidad, Profile


import re
import requests
import whois
from .models import Universidad
from urllib.parse import urlparse
import threading


def get_universidad_from_email(email: str) -> Universidad:
    """
    Detecta o crea una Universidad real a partir del dominio del correo.
    Usa WHOIS y el título/meta del sitio web real.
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
        if any(palabra in org.lower() for palabra in ["universidad", "instituto", "corporación", "politécnico","servicio"]):
            nombre = org.title()
            fuente = "whois"
    except Exception:
        pass

    # 3️⃣ Leer el sitio web directamente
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

                    # 🔹 Intentar obtener <meta property="og:site_name">
                    match_meta = re.search(r'<meta[^>]+property=["\']og:site_name["\'][^>]+content=["\']([^"\']+)["\']', html, re.IGNORECASE)
                    if match_meta:
                        nombre = match_meta.group(1).strip()
                        fuente = "sitio_web"
                        break

                    # 🔹 O leer el <title>
                    match_title = re.search(r'<title[^>]*>(.*?)</title>', html, re.IGNORECASE | re.DOTALL)
                    if match_title:
                        title = match_title.group(1).strip()
                        if any(p in title.lower() for p in ["universidad", "instituto", "corporación", "politécnico", "college"]):
                            nombre = re.sub(r'\s*\|\s*.*', '', title).title()
                            fuente = "sitio_web"
                            break
            except Exception:
                continue

    # 4️⃣ Si no se encontró nada verificable
    if not nombre:
        nombre = dominio
        fuente = "desconocido"

    universidad, _ = Universidad.objects.get_or_create(
        dominio=dominio,
        defaults={"nombre": nombre, "fuente": fuente}
    )

    # En caso de que existiera pero sin nombre
    if not universidad.nombre:
        universidad.nombre = nombre
        universidad.fuente = fuente
        universidad.save()

    return universidad

################ arreglar lo de universidades jeje """""##############################"
def detectar_universidad_en_segundo_plano(user_id, email):
    from .models import Profile, Universidad
    from django.contrib.auth.models import User
    user = User.objects.filter(id=user_id).first()
    if not user:
        return
    try:
        universidad = get_universidad_from_email(email)
        profile = user.profile
        profile.universidad = universidad
        profile.save()
    except Exception as e:
        print("Error detectando universidad:", e)

@api_view(['POST'])
def register_user(request):
    """
    Crea un nuevo usuario y su perfil asociado automáticamente detectando la universidad.
    """
    try:
        username = request.data.get('username')
        first_name = request.data.get('first_name')
        last_name = request.data.get('last_name')
        email = request.data.get('email')
        password = request.data.get('password')
        fecha_nacimiento = request.data.get('fecha_nacimiento')

        # 🚨 Validaciones básicas
        if not all([username, first_name, last_name, email, password, fecha_nacimiento]):
            return Response({'error': 'Todos los campos son requeridos'}, status=status.HTTP_400_BAD_REQUEST)

        if User.objects.filter(username=username).exists():
            return Response({'error': 'Ese usuario ya existe'}, status=status.HTTP_400_BAD_REQUEST)

        if User.objects.filter(email=email).exists():
            return Response({'error': 'Ya existe una cuenta con ese correo'}, status=status.HTTP_400_BAD_REQUEST)

        # 👤 Crear usuario base
        user = User.objects.create(
            username=username,
            first_name=first_name,
            last_name=last_name,
            email=email,
            password=make_password(password)
        )
        threading.Thread(target=detectar_universidad_en_segundo_plano, args=(user.id, email)).start()

        # 🧩 Crear perfil asociado
        profile = Profile.objects.create(
            user=user,
            fecha_nacimiento=fecha_nacimiento,
        )

        # ✅ Respuesta serializable (sin enviar el objeto completo)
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
            },
            'universidad_detectada': {
                'nombre': universidad.nombre if universidad else None,
                'dominio': universidad.dominio if universidad else None,
                'fuente': universidad.fuente if universidad else None,
            }
        }, status=status.HTTP_201_CREATED)

    except Exception as e:
        return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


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
    profile.foto_perfil = request.FILES.get('foto_perfil', profile.foto_perfil)
    profile.save()

    return Response({'message': 'Perfil actualizado con éxito 😎'})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def enable_2fa(request):
    profile = request.user.profile
    totp = pyotp.TOTP(profile.otp_secret)
    uri = totp.provisioning_uri(name=profile.user.username, issuer_name="LeMarTek Cloud")

    # generar QR base64
    qr = qrcode.make(uri)
    buffer = BytesIO()
    qr.save(buffer, format="PNG")
    qr_b64 = base64.b64encode(buffer.getvalue()).decode()

    profile.is_2fa_enabled = True
    profile.save()

    return Response({"qr_code_base64": qr_b64, "otp_uri": uri})
