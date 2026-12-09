"""Billing service settings, read from config/billing.ini."""
import configparser

_parser = configparser.ConfigParser()
_parser.read('config/billing.ini')

HOST = _parser.get('billing', 'bind_host', fallback='127.0.0.1')
PORT = _parser.getint('billing', 'bind_port', fallback=8080)
DEBUG = _parser.getboolean('billing', 'debug', fallback=False)
