with open("index.html", "r", encoding="utf-8") as f:
    html = f.read()

replacements = [
    ('"id":"prada-paradoxe-50","brand":"Prada","name":"Paradoxe Eau de Parfum","variant":"Eau de parfum rechargeable · 50 ml","category":"Parfums","ref":"50 ml · Eau de Parfum","initial":"PR","image":"https://notinoimg.com"',
     '"id":"prada-paradoxe-50","brand":"Prada","name":"Paradoxe Eau de Parfum","variant":"Eau de parfum rechargeable · 50 ml","category":"Parfums","ref":"50 ml · Eau de Parfum","initial":"PR","image":"https://perfumeriacomas.com"'),
    ('"id":"ysl-libre-50","brand":"Yves Saint Laurent","name":"Libre Eau de Parfum","variant":"Eau de parfum rechargeable · 50 ml","category":"Parfums","ref":"50 ml · Eau de Parfum","initial":"YSL","image":"https://notinoimg.com"',
     '"id":"ysl-libre-50","brand":"Yves Saint Laurent","name":"Libre Eau de Parfum","variant":"Eau de parfum rechargeable · 50 ml","category":"Parfums","ref":"50 ml · Eau de Parfum","initial":"YSL","image":"https://perfumeriacomas.com"'),
    ('"id":"lancome-lveb-50","brand":"Lancôme","name":"La Vie Est Belle","variant":"Eau de parfum rechargeable · 50 ml","category":"Parfums","ref":"50 ml · Eau de Parfum","initial":"LAN","image":"https://notinoimg.com"',
     '"id":"lancome-lveb-50","brand":"Lancôme","name":"La Vie Est Belle","variant":"Eau de parfum rechargeable · 50 ml","category":"Parfums","ref":"50 ml · Eau de Parfum","initial":"LAN","image":"https://perfumeriacomas.com"'),
    ('"id":"kerastase-elixir-75","brand":"Kérastase","name":"Elixir Ultime L\'Huile Originale","variant":"Huile capillaire rechargeable · 75 ml","category":"Cheveux","ref":"75 ml · Huile Originale","initial":"KER","image":"https://notinoimg.com"',
     '"id":"kerastase-elixir-75","brand":"Kérastase","name":"Elixir Ultime L\'Huile Originale","variant":"Huile capillaire rechargeable · 75 ml","category":"Cheveux","ref":"75 ml · Huile Originale","initial":"KER","image":"https://perfumeriacomas.com"'),
    ('"id":"laneige-lip-mask-20","brand":"Laneige","name":"Lip Sleeping Mask Berry","variant":"Masque de nuit lèvres · 20 g","category":"Skincare","ref":"20 g · Berry","initial":"LAN","image":"https://notinoimg.com"',
     '"id":"laneige-lip-mask-20","brand":"Laneige","name":"Lip Sleeping Mask Berry","variant":"Masque de nuit lèvres · 20 g","category":"Skincare","ref":"20 g · Berry","initial":"LAN","image":"https://perfumesclub.com"'),
    ('"id":"lrp-hyalu-b5-30","brand":"La Roche-Posay","name":"Hyalu B5 Sérum Suractivé","variant":"Sérum anti-rides repulpant · 30 ml","category":"Skincare","ref":"30 ml · Hyalu B5","initial":"LRP","image":"https://redcare-pharmacie.fr"',
     '"id":"lrp-hyalu-b5-30","brand":"La Roche-Posay","name":"Hyalu B5 Sérum Suractivé","variant":"Sérum anti-rides repulpant · 30 ml","category":"Skincare","ref":"30 ml · Hyalu B5","initial":"LRP","image":"https://perfumeriacomas.com"'),
    ('"id":"caudalie-vinoperfect-30","brand":"Caudalie","name":"Vinoperfect Sérum Éclat Anti-Taches","variant":"Sérum visage · 30 ml","category":"Skincare","ref":"30 ml · Vinoperfect","initial":"CAU","image":"https://redcare-pharmacie.fr"',
     '"id":"caudalie-vinoperfect-30","brand":"Caudalie","name":"Vinoperfect Sérum Éclat Anti-Taches","variant":"Sérum visage · 30 ml","category":"Skincare","ref":"30 ml · Vinoperfect","initial":"CAU","image":"https://redcare-pharmacie.fr"')
]

for old, new in replacements:
    html = html.replace(old, new)

with open("index.html", "w", encoding="utf-8") as f:
    f.write(html)
print("Photos mises a jour !")
