import debuggee

debuggee.setup()

import os
import sys

from django.conf import settings
from django.core.management import execute_from_command_line
from django.core.management.commands.runserver import Command as RunServerCommand
from django.core.signals import request_finished
from django.dispatch import receiver
from django.http import HttpResponse
from django.template import loader
from django.utils import autoreload


exiting = False


@receiver(request_finished)
def on_request_finished(sender, **kwargs):
    if exiting:
        os._exit(0)


settings.configure(
    MIDDLEWARE=[],
    DEBUG=True,
    SECRET_KEY="Placeholder_CD8FF4C1-7E6C-4E45-922D-C796271F2345",
    ROOT_URLCONF=sys.modules[__name__],
    SETTINGS_MODULE="",  # Added to avoid a KeyError during shutdown on the bad template test.
    TEMPLATES=[
        {
            "BACKEND": "django.template.backends.django.DjangoTemplates",
            "APP_DIRS": True,
            "DIRS": [os.path.join(os.path.dirname(__file__), "templates")],
        }
    ],
)


original_on_bind = RunServerCommand.on_bind


def on_bind(self, server_port):
    # Import lazily so that the autoreloader parent does not consume the
    # backchannel connection intended for the server child.
    from debuggee import backchannel

    backchannel.send({"host": self.addr, "port": server_port, "pid": os.getpid()})
    original_on_bind(self, server_port)


RunServerCommand.on_bind = on_bind


original_iter_all_python_module_files = autoreload.iter_all_python_module_files


def iter_all_python_module_files():
    # Django's autoreloader looks up sorted(sys.modules) keys one by one. On
    # free-threaded builds, importlib can briefly remove a module that another
    # thread is importing, so that lookup can raise KeyError and crash the server
    # child. Retry so that the reloader takes a fresh snapshot instead.
    for _ in range(3):
        try:
            return original_iter_all_python_module_files()
        except KeyError:
            pass
    return original_iter_all_python_module_files()


autoreload.iter_all_python_module_files = iter_all_python_module_files


def home(request):
    title = "hello"
    content = "Django-Django-Test"
    template = loader.get_template("hello.html")  # @bphome
    context = {"title": title, "content": content}
    return HttpResponse(template.render(context, request))


def bad_route_handled(request):
    try:
        raise ArithmeticError("Hello")  # @exc_handled
    except Exception:
        pass
    title = "hello"
    content = "Django-Django-Test"
    template = loader.get_template("hello.html")
    context = {"title": title, "content": content}
    return HttpResponse(template.render(context, request))


def bad_route_unhandled(request):
    raise ArithmeticError("Hello")  # @exc_unhandled
    title = "hello"
    content = "Django-Django-Test"
    template = loader.get_template("hello.html")
    context = {"title": title, "content": content}
    return HttpResponse(template.render(context, request))


def bad_template(request):
    title = "hello"
    content = "Django-Django-Test"
    context = {"title": title, "content": content}
    template = loader.get_template("bad.html")
    return HttpResponse(template.render(context, request))


def exit_app(request):
    global exiting
    exiting = True
    return HttpResponse("Done")


from django.urls import path

urlpatterns = [
    path("home", home, name="home"),
    path("handled", bad_route_handled, name="bad_route_handled"),
    path("unhandled", bad_route_unhandled, name="bad_route_unhandled"),
    path("badtemplate", bad_template, name="bad_template"),
    path("exit", exit_app, name="exit_app"),
]

if __name__ == "__main__":
    execute_from_command_line(sys.argv)
