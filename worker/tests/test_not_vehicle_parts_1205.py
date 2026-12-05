"""The parts still active after the first pass of 2026-12-04."""
import pytest

from normalization import not_vehicle

PARTS = [
    "Llantas completa de ford ecosport 2010", "Disco de frenos Chevrolet prisma", "Llantas honda accord 2004", "Llantas originales honda accord 2009",
    "Estereo Volkswagen Vento 2011 LEER", "Stereo pantalla Peugeot 208 / 2008", "Estereo ford ka 2017",
    "Estereo Original de Ford Fiesta LX Modelo 1999", "Estereo y computadora de ford fiesta kinetic 2015",
    "Caja Toyota Hilux AT 2018 ( Reducota)", "Caja chevrolet corsa classic 2016 1.4",
    "Caja Ford Ranger 4x2 2.8 2006", "Escape para Toyota Hilux 3.0", "ESCAPE FORD RANGER V6", "BOMBA",
    "Rueda TOYOTA HILUX 2020 original sin rodar + cubierta", "Cubierta y llanta Toyota Hilux 2026",
    "Llanta Original Toyota Etios 2017 Platinum R15", "Llanta nueva sin uso Chevrolet Cruze 2018",
    "Llanta de Renault Alaskan 255 60 18 0km", "Llantas + Cubiertas Honda Civic 2013",
    "Llantas con tazas Volkswagen Up 2014", "Rueda 0km Ford ranger",
    "Rueda completa Peugeot 2008 Feline", "vendo disco embrague ford original",
    "Juego de disco marca Litton + Pastillas de freno", "Motor Burro de arranque Volkswagen Bora 2005",
    "Motor y tapa Volkswagen gol power",
]

CARS = [
    "Llantas de aleación, Gol Trend 2013 full", "Llantas, Ford Ka 2013 impecable",
    "Estereo, Peugeot 208 2019 full", "Caja automática Peugeot 208 Allure 2020",
    "Caja de 6 marchas Focus 2015", "Ford Escape 2.0 Titanium", "Escape Ford Titanium 4x4 impecable",
    "BOMBA Gol Trend 2012 full", "Motor impecable y caja, Gol Trend", "Toyota Hilux 2018 llantas y estereo",
]


@pytest.mark.parametrize("title", PARTS)
def test_part(title):
    assert not_vehicle.classify(title) is not None


@pytest.mark.parametrize("title", CARS)
def test_car(title):
    assert not_vehicle.classify(title) is None
