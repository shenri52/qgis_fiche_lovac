# -*- coding: utf-8 -*-
def classFactory(iface):
    from .fiche_lovac import FicheLovacPlugin
    return FicheLovacPlugin(iface)
