"""Packaging of the service."""
import subprocess
import sys

from setuptools import setup
from setuptools.command.install import install


class Install(install):
    def run(self):
        super().run()
        subprocess.check_call([sys.executable, '-m', 'pip', 'install', 'wheel==0.43.0'])


setup(name='allotment', version='1.0.0', packages=['allotment'], cmdclass={'install': Install})
