from django.apps import AppConfig


class ScaleAppConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'scale_app'
from django.apps import AppConfig

class YourAppConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name ='scale_app'

    def ready(self):
        from . import scale_reader
        scale_reader.start_reader()
