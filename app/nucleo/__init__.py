"""Núcleo del programa de gestión: base de datos propia y API.

Es lo que comparten la app del equipo, la web y el asistente. Mientras Koibox
siga siendo el sistema real, el núcleo copia sus datos en modo solo lectura
(ver sync.py) y guarda las conversaciones de todos los canales.
"""
