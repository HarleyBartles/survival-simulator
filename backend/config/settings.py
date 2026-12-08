import os

SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY', 'local-development-only')
DEBUG = os.environ.get('DJANGO_DEBUG', '1') == '1'
ALLOWED_HOSTS = ['localhost', '127.0.0.1', 'testserver']
CSRF_TRUSTED_ORIGINS = ['http://127.0.0.1:5173', 'http://localhost:5173']
ROOT_URLCONF = 'config.urls'
INSTALLED_APPS = ['django.contrib.contenttypes', 'django.contrib.auth', 'rest_framework', 'simulation']
MIDDLEWARE = ['django.middleware.common.CommonMiddleware']
DATABASES = {'default': {'ENGINE': 'django.db.backends.mysql', 'NAME': os.environ.get('MYSQL_DATABASE', 'survival'), 'USER': os.environ.get('MYSQL_USER', 'survival'), 'PASSWORD': os.environ.get('MYSQL_PASSWORD', 'local-survival'), 'HOST': os.environ.get('MYSQL_HOST', '127.0.0.1'), 'PORT': os.environ.get('MYSQL_PORT', '33316'), 'OPTIONS': {'charset': 'utf8mb4'}}}
DATABASES['default']['TEST'] = {'NAME': os.environ.get('MYSQL_TEST_DATABASE', 'test_survival')}
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
USE_TZ = True
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {'simulation_console': {'class': 'logging.StreamHandler'}},
    'loggers': {
        'simulation.worker': {
            'handlers': ['simulation_console'],
            'level': 'INFO',
            'propagate': True,
        },
    },
}
