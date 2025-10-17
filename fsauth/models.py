from django.db import models
from django.contrib.auth.models import User
import pyotp
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework.decorators import api_view
from rest_framework.response import Response
from django.contrib.auth import authenticate
from rest_framework.permissions import IsAuthenticated
from rest_framework.decorators import permission_classes
import pyotp, base64, qrcode
from io import BytesIO

def generate_otp_secret():
    """Genera un secreto único para 2FA"""
    return pyotp.random_base32()


class Universidad(models.Model):
    dominio = models.CharField(max_length=100, unique=True)
    nombre = models.CharField(max_length=200)
    fuente = models.CharField(max_length=50, default="local")  # 'local', 'alias', 'whois', 'inferido'
    fecha_registro = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.nombre} ({self.dominio})"


class Profile(models.Model):
    # 🔗 Relación 1:1 con el usuario base
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")

    # 📚 Información académica
    universidad = models.ForeignKey(
        Universidad, on_delete=models.SET_NULL, null=True, blank=True, related_name="perfiles"
    )
    carrera = models.CharField(max_length=150, blank=True)
    semestre = models.PositiveIntegerField(null=True, blank=True)
    fecha_nacimiento = models.DateField(null=True, blank=True)

    # 💼 Información profesional / técnica
    rol = models.CharField(
        max_length=20,
        choices=[
            ("estudiante", "Estudiante"),
            ("profesor", "Profesor"),
            ("admin", "Administrador"),
        ],
        default="estudiante",
    )
    descripcion = models.TextField(blank=True)
    foto_perfil = models.ImageField(upload_to="profiles/", null=True, blank=True)

    # ☁️ Datos del hosting educativo
    plan = models.CharField(
        max_length=20,
        choices=[
            ("free", "Gratuito"),
            ("builder", "Builder"),
            ("prodigy", "Prodigy"),
            ("enterprise", "Enterprise"),
        ],
        default="free",
    )
    ram_disponible = models.DecimalField(max_digits=5, decimal_places=3, default=0.500)  # en MB
    recursos_activos = models.IntegerField(default=0)
    limite_recursos = models.IntegerField(default=3)

    # 🔒 Seguridad
    otp_secret = models.CharField(max_length=32, default=generate_otp_secret)
    is_2fa_enabled = models.BooleanField(default=False)
    email_verificado = models.BooleanField(default=False)

    # ⚙️ Otros
    fecha_registro = models.DateTimeField(auto_now_add=True)
    ultima_actividad = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.user.username

    def get_otp_uri(self):
        """Devuelve el URI para apps de autenticación como Google Authenticator"""
        totp = pyotp.TOTP(self.otp_secret)
        return totp.provisioning_uri(
            name=self.user.username,
            issuer_name="LeMarTek Cloud"
        )


from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework.decorators import api_view
from rest_framework.response import Response
from django.contrib.auth import authenticate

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
