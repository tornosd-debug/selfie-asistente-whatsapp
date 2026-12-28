"""Fichas de venta de los productos: «para qué sirve» y argumentos para que las empleadas los recomienden.

Se escribieron investigando cada marca y línea en su web oficial y en tiendas profesionales (dic-2026). Se asignan por
el nombre del producto con reglas (de la más concreta a la más general), porque Koibox no trae descripciones.
Reglas de redacción acordadas con david: nada de promesas médicas o sanitarias (se habla de aspecto, sensación y
cuidado, no de curar ni tratar); lo que no se pudo comprobar en fuentes fiables queda con `revisar=True` para que
alguien del equipo lo confirme con el proveedor, y el texto es solo lo que se ve en el propio nombre.
"""
from __future__ import annotations

import re
import unicodedata

# (patrón sobre el nombre sin tildes y en minúsculas, marca, para qué sirve, argumentos de venta, revisar)
_REGLAS: list[tuple[str, str, str, list[str], bool]] = [
    # --- Tahe ---
    (r"infusion.*radiance|monodosis infusion gold radiance", "Tahe",
     "Monodosis de 2 fases (A+B) para dar luz y brillo a rubios y mechas; refuerza el reflejo dorado del tono.",
     ["Se aplica en 10 minutos en el salón o en casa, sin ir de peluquería.", "Ideal para rubias y mechas apagadas.",
      "Formato monodosis: la clienta prueba por poco dinero y repite."], False),
    (r"infusion.*(anti-?frizz|style)", "Tahe",
     "Monodosis de 2 fases (A+B) con oro líquido, provitamina B5 y vitamina E para domar el encrespado y dar forma suave al cabello rizado u ondulado.",
     ["Para quien lucha contra el encrespado.", "Efecto en una sola aplicación, formato fácil de llevar.",
      "Combina con el alisado o el método curly."], False),
    (r"monodosis infusion|infusion gold|infusion a\+b", "Tahe",
     "Monodosis de 2 fases (A+B) con oro líquido y queratina pura que aporta brillo y nutrición al cabello y mejora su aspecto en una sola aplicación.",
     ["Brillo y suavidad visibles desde el primer uso.", "Se añade a cualquier servicio de peluquería como extra.",
      "Monodosis barata: compra de impulso en caja."], False),
    (r"champu oleo control", "",
     "Champú para cabello con tendencia a engrasarse (línea Oleo Control).", ["Para cabello graso: pregunta cómo lo tiene."], True),
    (r"dry shampoo", "",
     "Champú en seco: refresca la raíz y da volumen sin necesidad de agua.", ["Útil entre lavados.", "Fácil de llevar en el bolso."], True),
    (r"laca|hairspray", "",
     "Laca de fijación para mantener el peinado.", ["Acabado profesional.", "Versión ecológica."], True),
    (r"gafas uva", "UVA",
     "Gafas de protección para los ojos durante la sesión de UVA.", ["Obligatorias en cada sesión.", "Las puede llevar la clienta como suyas."], False),
    (r"aceite.*cuticul|cuticulas roll", "Uñas",
     "Aceite de cutículas para hidratar y suavizar cutículas y uñas.", ["Se aplica a diario.", "Roll-on cómodo para el bolso."], True),
    (r"depilfax|depilflax.*exfol|exfoliante volcanico", "Depilflax",
     "Exfoliante con arena volcánica para preparar la piel antes de depilar y mantenerla suave.",
     ["Se usa 1-2 veces por semana.", "Piel preparada para la depilación."], True),
    (r"crema de manos", "Cuidado personal",
     "Crema de manos de uso diario; el nombre indica la fragancia o el tipo de piel (piel seca y sensible, cereza y loto, limón…).",
     ["Compra rápida en mostrador.", "Buen regalo."], True),
    (r"coralip|special pack new lip", "SkinClinic",
     "Bálsamo labial con ácido hialurónico (Coralip) para cuidar y suavizar el contorno de los labios.",
     ["Hidratación y aspecto más suave de labios.", "Se vende bien como detalle."], False),
    (r"naturys|multi-peptide", "Naturys",
     "Sérum facial con múltiples péptidos para cuidar la piel del rostro.", ["Se aplica de día o de noche."], True),
    (r"ir solar|prosolaris|protector solar|aceite solar", "Protección solar",
     "Protección solar facial o corporal con SPF; el factor indica cuánto protege.",
     ["Se reaplica cada 2 horas en exposición.", "Imprescindible en verano."], True),
    (r"exfoliante aloe", "Kefus",
     "Exfoliante con aloe vera para retirar las células muertas y dejar la piel suave e hidratada.",
     ["Se usa 1-2 veces por semana.", "Aloe vera: sensación fresca."], True),
    (r"revitalizing day cream", "Anesi (Epigenesse)",
     "Crema de día hidratante y sedosa con proteínas vegetales, oligosacáridos y ceramidas, de la línea antiedad Epigenesse.",
     ["Hidrata y protege la piel durante el día.", "Línea profesional Anesi: se recomienda tras la cabina."], False),
    (r"flash lift", "Anesi (Epigenesse)",
     "Ampollas de efecto lifting inmediato de la línea Epigenesse para dar firmeza visual a la piel.",
     ["Efecto tensor visible, ideal antes de una ocasión especial.", "Formato ampolla de un solo uso."], False),
    (r"ampolla color lumiere", "Tahe",
     "Ampolla de color (Lumière) para refrescar o matizar el tono entre visitas; el color exacto lo marca el número de la ampolla.",
     ["Mantiene el tono entre tinte y tinte.", "Se aplica en pocos minutos."], True),
    (r"peptide t98.*champ(u|oo)", "Tahe",
     "Champú vegano sin sulfatos con péptidos para cabello que pierde densidad: limpia, nutre y cuida el cuero cabelludo.",
     ["Rutina completa con el concentrado: champú + concentrado.", "Fórmula vegana, para mujer y hombre.",
      "Muy pedido: es de lo que más sale en caja."], False),
    (r"peptide t98.*concentrate|peptide t98.*concentrado", "Tahe",
     "Concentrado con cóctel de péptidos que se aplica en el cuero cabelludo para dar densidad y fuerza al cabello.",
     ["Se usa como programa: constancia de varias semanas.", "Fórmula vegana y 99% natural.",
      "Se recomienda junto al champú T98."], False),
    (r"pack peptide t98", "Tahe",
     "Pack con champú y concentrado Peptide T98 para seguir la rutina completa de cuidado del cuero cabelludo y densidad capilar.",
     ["Más barato que por separado.", "Programa completo en una sola compra.", "Buen regalo."], False),
    (r"magic rizos|curly", "Tahe (Magic Rizos)",
     "Línea para cabello rizado y ondulado (método curly): define el rizo, controla el encrespado y lo mantiene hidratado.",
     ["Imprescindible si la clienta sigue el método curly.", "Define sin apelmazar ni dejar costra.",
      "Sin aclarado en activadores y mascarillas: rutina rápida."], False),
    (r"tricology", "Tahe (Tricology)",
     "Línea de cuidado del cuero cabelludo y del cabello con tendencia a perder fuerza o grasa: limpia, equilibra y refresca.",
     ["Pensada para cuidar la raíz, no solo el largo.", "Gama completa: champú, tónico, tratamiento y spray.",
      "Alternativa de rutina de casa tras un tratamiento en el salón."], False),
    (r"flash beauty|keratin gold|oro liquido|golden oil|glam potion", "Tahe",
     "Línea nutritiva y de brillo de Tahe con aceites, queratina y oro líquido: deja el cabello suave, con brillo y fácil de peinar.",
     ["Brillo y suavidad desde la primera aplicación.", "Se nota en el tacto y se ve en foto.",
      "Producto de acabado: perfecto para llevarse tras el peinado."], False),
    (r"tinte organic", "Tahe Organic Care",
     "Tinte permanente de la línea Organic de Tahe, con ingredientes de origen vegetal; el número indica el tono.",
     ["Cobertura de canas con fórmula más natural.", "Cuida el cuero cabelludo."], True),
    (r"\borganic\b|pomada capilar|tahe organic", "Tahe Organic Care",
     "Línea ecológica de Tahe con ingredientes de origen vegetal: cuida y trata el cabello según su necesidad (grueso, fino, rizado, anticaída…).",
     ["Fórmula vegetal, sin sulfatos agresivos.", "Para clientas que piden algo más natural.",
      "Cada referencia se elige por tipo de cabello: pregunta cómo lo tiene."], False),
    (r"botanic styling|espuma de fijacion", "Tahe",
     "Espuma de fijación Botanic Styling con extracto de camelia: da cuerpo y sujeta el peinado con brillo.",
     ["Sujeta sin dejar el pelo duro.", "Fijación flexible para el día a día."], False),
    # --- Nyce Luxury Care ---
    (r"no yellow|blondy|beautox blondy", "Nyce (Luxury Care)",
     "Línea Beautox Blondy System para rubios, mechas y canas: neutraliza el tono amarillo y mantiene el rubio frío y brillante.",
     ["Para rubias y canosas que se quejan de amarillear.", "Champú, mascarilla y acondicionador se complementan.",
      "Pigmento violeta: nunca dejar más de lo indicado."], False),
    (r"beautox (express|peace)", "Nyce (Luxury Care)",
     "Tratamiento Beautox de Nyce para rellenar la fibra del cabello y dejarlo con brillo, suave y con cuerpo.",
     ["Efecto relleno y cuerpo desde la primera vez.", "Formato intensivo para añadir a un servicio."], False),
    (r"discipline", "Nyce (Luxury Care)",
     "Línea Discipline para cabello encrespado o rebelde: suaviza, controla el volumen y facilita el peinado.",
     ["Alisa y domestica el encrespado en casa.", "Para cabello grueso o con frizz.", "Mantenimiento del alisado."], False),
    (r"color (illuminating|restoring)", "Nyce (Luxury Care)",
     "Línea Color para cabello teñido: protege el color, lo mantiene vivo y aporta brillo.",
     ["Alarga la vida del tinte.", "Imprescindible tras cada coloración.", "Se vende bien como pack."], False),
    (r"\bevita\b", "Nyce (Luxury Care)",
     "Línea Evita para cabello dañado o castigado: reconstruye el aspecto de la fibra, nutre y aporta brillo.",
     ["Para cabello seco o muy tratado.", "Buen complemento tras decoloración o planchas."], False),
    (r"volume thickening", "Nyce (Luxury Care)",
     "Línea para dar volumen y cuerpo a cabello fino o sin fuerza.",
     ["Efecto cuerpo sin apelmazar.", "Para melenas finas."], False),
    (r"i want|luxury tools|create fiber", "Nyce (Luxury Tools)",
     "Producto de acabado y styling de Luxury Tools (Nyce): sirve para dar forma, brillo o textura al peinado.",
     ["Acabado profesional en casa.", "Se prueba en el salón antes de llevárselo."], True),
    (r"ev.?ry|biorganicare", "Nyce (Ev'ry)",
     "Línea Ev'ry de cuidado del cuero cabelludo: limpia, equilibra y revitaliza según el tipo (energizante, voluminizador, equilibrante).",
     ["Se elige por tipo de cuero cabelludo.", "Complementa los tratamientos del salón."], False),
    (r"dyemask", "Nyce",
     "Mascarilla con pigmento de color (verde) para dar un matiz de fantasía; el color depende del tono.",
     ["Cambia el tono sin tinte permanente.", "Se prueba antes en una mecha."], True),
    # --- Otras de peluquería ---
    (r"biocolor", "Bellerans",
     "Línea Biocolor de Bellerans para cabello teñido: cuida el color y lo mantiene brillante más tiempo.",
     ["Alarga el color del tinte.", "Cosmética natural y botánica."], False),
    (r"bonder plex|plex defender", "Marca por confirmar",
     "Mascarilla de reparación tipo «plex» para cabello decolorado o dañado.", ["Refuerza el cabello castigado."], True),
    (r"suncare|protective spray|pack solar|proteccion solar", "Marca por confirmar",
     "Protector solar capilar para llevar en verano o a la playa: protege el cabello del sol, sal y cloro.",
     ["Imprescindible en verano.", "Fácil de aplicar en spray."], True),
    (r"oleo control|mascarilla sin aclarado|mascarilla.*(grueso|fino) y seco|pre-?lavado|mascarilla capilar intensiva|mascarilla reparadora polar", "",
     "Mascarilla capilar de Tahe según el tipo de cabello y la necesidad (control del aceite, nutrición, prelavado…).",
     ["Se elige por tipo: pregunta si el cabello es fino, grueso, seco o graso.", "Se usa 1-2 veces por semana."], True),
    (r"ampollas? .*hialuron", "Kefus",
     "Ampollas de ácido hialurónico para hidratar e iluminar la piel del rostro como programa intensivo.",
     ["Programa intensivo de 1 ampolla por noche durante unas semanas.", "Piel más hidratada y con aspecto jugoso."], False),
    (r"ampollas? caida|hair loss", "Por confirmar",
     "Ampollas de cuidado del cuero cabelludo para cabello que pierde fuerza (programa de temporada).",
     ["Programa corto en cambios de estación."], True),
    (r"mesoheal", "Por confirmar",
     "Mascarilla post-tratamiento para calmar y dejar la piel confortable tras un servicio de cabina.",
     ["Se aplica en cabina tras el tratamiento."], True),
    (r"plancha", "Herramientas",
     "Plancha de pelo para alisar o dar forma; herramienta de venta, no cosmético.", ["Útil para quien se peina en casa."], True),
    # --- Estética: Anesi ---
    (r"fresh mix jelly", "Anesi",
     "Gel-sérum concentrado «Fresh Mix» que se mezcla en el momento (ácido hialurónico, vitamina C o niacinamida) para hidratar e iluminar la piel.",
     ["Se mezcla al momento: activo fresco.", "Ritual de cabina con activos intensos.", "Piel más jugosa e iluminada."], False),
    (r"hyaluron|brightening complex|cell ballance|eye contour|luminosity|final care|epigenesse|flash lift|renewel|revitalizing|infini jeunesse|stem c3|cellular 3|rebellion|creme eclat|harmonie|serum extreme", "Anesi",
     "Línea facial de Anesi (hidratación, luminosidad, antiedad): cada referencia es un cosmético facial de uso en casa tras el tratamiento de cabina.",
     ["Mantiene en casa el efecto de la cabina.", "Se recomienda según el tipo de piel y la edad.", "Línea profesional, no de supermercado."], True),
    (r"aqua vital|mousse radiance|dermo control|dermo contr|emulsion purifiante|lotion dermo|cleansing milk|gel activator|3d aqua toner", "Anesi",
     "Línea de limpieza y base facial de Anesi: limpia, tonifica y prepara la piel (Aqua Vital hidrata; Dermo Contrôle para piel mixta/grasa).",
     ["Rutina de limpieza profesional en casa.", "Base de cualquier tratamiento facial."], False),
    (r"soin du corps|objectif (minceur|fermet)|lipoaminocel|aminofirm", "Anesi",
     "Crema corporal profesional de Anesi para sesiones de cuerpo y uso en casa: reafirmar o moldear el aspecto de la piel.",
     ["Complementa los tratamientos corporales.", "Efecto térmico agradable en masaje."], False),
    # --- Kefus ---
    (r"gel aloe|aloe", "Kefus",
     "Gel de aloe vera (99% o con rosa mosqueta y argán) que hidrata, refresca y calma la piel; sirve tras el sol, la depilación o el láser.",
     ["Producto multiuso: tras el sol, tras la depilación, cara y cuerpo.", "Aloe vera puro, formato grande rentable.", "Oferta ideal tras el UVA."], False),
    (r"body milk|locion corporal", "Kefus",
     "Leche corporal hidratante y suavizante con aloe vera y vitamina E para piel seca o sensible.",
     ["Ligera, de rápida absorción.", "Ideal tras la depilación y el UVA."], False),
    (r"leche limpiadora|exfoliante aloe|kefus", "Kefus",
     "Cuidado básico de piel de Kefus (limpieza, exfoliación) con aloe vera.", ["Rutina sencilla y económica."], False),
    # --- Depilación / UVA ---
    (r"inhibidor vello|starpil", "Starpil",
     "Monodosis post-depilación que hidrata y suaviza la piel y ayuda a retrasar el crecimiento del vello, alargando el tiempo entre depilaciones.",
     ["Se aplica tras la cera o el láser.", "Alarga el efecto de la depilación.", "Formato monodosis: se la lleva puesta."], False),
    (r"mousse post depil|depilfax|depilflax", "Depilflax",
     "Mousse post-depilación que calma, refresca e hidrata la piel tras la depilación y ayuda a restaurar su manto hidrolipídico.",
     ["Calma y refresca el enrojecimiento tras la cera.", "Textura mousse, nada pegajosa.", "También sirve como hidratante diaria."], False),
    (r"exfoliante volcanico", "Depilflax",
     "Exfoliante con arena volcánica para preparar la piel antes de depilar y evitar vello enquistado en el aspecto de la piel.",
     ["Se usa 1-2 veces por semana antes de depilar.", "Piel más suave y preparada."], True),
    (r"bronceado|rainbow lotion|dark leg|australian gold|gafas uva", "Australian Gold / UVA",
     "Producto para el bronceado en UVA: los aceleradores y bronceadores preparan la piel para broncearse más rápido; las gafas protegen los ojos en cabina.",
     ["Mejor color en menos sesiones.", "Obligatorias las gafas en cada sesión de UVA."], False),
    # --- Uñas ---
    (r"esmalte|thuya|protein hardener|instant shine|endurecedor|aceite.*cuticul|cuticulas|crisnail|color me", "Thuya",
     "Esmalte y tratamientos de uñas de Thuya: el número indica el color; el Protein Hardener fortalece uñas blandas y el Instant Shine seca y da brillo.",
     ["Color duradero en casa.", "El tratamiento se aplica como base.", "Se prueba el tono en el salón."], False),
    (r"\blima\b|taco blanco", "Uñas",
     "Lima para uñas naturales o artificiales; el grano indica la dureza.", ["Accesorio barato de compra de impulso."], True),
    # --- Cuerpo / complementos ---
    (r"guantes|calcet", "Hidratación manos/pies",
     "Guantes y calcetines de hidratación para manos y pies tras aplicar crema o tratamiento.",
     ["Potencian la crema en casa.", "Detalle práctico de regalo."], True),
    (r"pantalon presoterapia", "Presoterapia",
     "Pantalón de presoterapia para las sesiones de piernas y cuerpo.", ["Material de la sesión."], True),
    (r"crema de manos|lipomit|coralip|balsamo labial|velvet hand|foot cream|crema regeneradora pestanas", "Cuidado personal",
     "Crema o bálsamo de manos, pies o labios de uso diario.", ["Compra rápida en mostrador.", "Buen regalo."], True),
    (r"barra labios|code colors|perfilador|base satin|bb cream|cc |cc$|double skin|lapiz|labial|velvet lips|perfect cream|maquillaje", "Tahe Maquillaje",
     "Maquillaje de Tahe (bases, BB/CC cream, perfiladores y labiales); el número o nombre indica el tono.",
     ["Se prueba el tono en la piel de la clienta.", "Fórmulas cuidadas."], False),
    (r"ir solar|prosolaris|protector solar|aceite solar|spf", "Protección solar",
     "Protección solar facial o corporal con SPF; el factor indica cuánto protege.",
     ["Se aplica cada 2 horas en exposición.", "Imprescindible en verano."], True),
    (r"cofre|special pack|pack ", "Pack / cofre",
     "Pack de varios productos de la misma línea en un solo formato regalo.", ["Más barato que por separado.", "Regalo listo."], True),
    (r"champu|shampoo|champoo", "Peluquería",
     "Champú profesional: limpia el cabello y el cuero cabelludo; la línea concreta indica para qué tipo de cabello es.",
     ["Mejor que uno de supermercado para mantener el servicio de peluquería.", "Pregunta qué tipo de cabello tiene."], True),
    (r"acondicionador|conditioner|cowash|leave-in|mascarilla|mask|serum|aceite|oil|spray|laca|hairspray|mousse capilar|gel|miracle|pomada|paste|dry shampoo|plancha", "Peluquería",
     "Producto de cuidado o acabado de peluquería; el nombre indica su uso (mascarilla, sérum, laca…).",
     ["Complementa el servicio del salón.", "Se prueba antes de comprar."], True),
    (r"productos varios|tanga", "Varios", "Concepto genérico o material de cabina; no tiene ficha propia.", [], True),
]

_SIN_FICHA = ("Sin información verificada todavía: pregunta al proveedor o a la responsable antes de recomendarlo.", [], True)


def _norm(t: str) -> str:
    t = unicodedata.normalize("NFD", t or "")
    return "".join(c for c in t if unicodedata.category(c) != "Mn").lower()


_COMPILADAS = [(re.compile(p), m, q, a, r) for p, m, q, a, r in _REGLAS]


def ficha_para(nombre: str) -> dict:
    """La ficha que corresponde al nombre de un producto. Siempre devuelve algo; `revisar` avisa de lo poco fiable."""
    n = _norm(nombre)
    for patron, marca, para_que, argumentos, revisar in _COMPILADAS:
        if patron.search(n):
            return {"marca": marca, "para_que": para_que, "argumentos": list(argumentos), "revisar": revisar}
    return {"marca": "", "para_que": _SIN_FICHA[0], "argumentos": [], "revisar": True}


def poner_ficha(p) -> bool:
    """Rellena la ficha de venta de un producto que no la tiene. Nunca pisa una ya escrita. Devuelve si cambió algo."""
    if (p.para_que or "").strip():
        return False
    f = ficha_para(p.nombre)
    p.ficha_marca, p.para_que = f["marca"], f["para_que"]
    p.argumentos, p.ficha_revisar = "\n".join(f["argumentos"]), f["revisar"]
    return True
