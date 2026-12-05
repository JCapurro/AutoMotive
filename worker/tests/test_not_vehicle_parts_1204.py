"""Parts that were still active as cars on 2026-12-04, several of them the
comparables that put a 1996 Fiesta's reference at USD 56.000."""
import pytest

from normalization import not_vehicle

PARTS = [
    "Brazo cardanico de dirección Ford Fiesta 1996 en adelante Hidráulico",
    "Brazo auxiliar Toyota Hilux 4x2 (1988 al 2004)",
    "Engranaje Selector Para Caja De Cambios Ford Ib5 Ka/fiesta",
    "Plafón de techo Ford Fiesta, Ecosport 2002 en adelante",
    "Movimiento Ford Fiesta 2003 mecánico (LEO)",
    "Retén de portón Ford Fiesta 96/2002 Sierra 96/99",
    "Filtro de nafta para ford ka",
    "Cacha de espejo Ford fiesta",
    "Carburador Ford falcon",
    "Turbo de Toyota Hilux 3.0 listo para colocar con garantía",
    "Turbo Ford Ranger",
    "TURBO NISSAN FRONTIER LE 2.8",
    "ESCAPE SILEN COMPLETO PEUGEOT 206 207 CON MÚLTIPLE",
    "Escape completo de toyota hilux",
    "Escape original Volkswagen Vento 1.4tsi",
    "Vendo escape Audi a1",
    "Escape Peugeot 307",
    "Tren delantero Toyota Hilux 4x4 con diferencial 97 al 2004",
    "Defensa Urbana Toyota Hilux 2009 2010 2011",
    "defensa toyota hilux",
    "Disco delantero de nissan march/note/versa",
    "Bomba Agua Citroën C4 1.6 Hdi Original",
    "Bomba dirección hidráulica Ford fiesta",
    "Bomba depresora toyota hilux",
    "BOMBA PEDAL DE EMBRAGUE / CILINDRO MAESTRO para FORD RANGER",
    "MOTOR SEMIARMADO VOLKSWAGEN SURAN 1.6 2011",
    "Motor semi armado de Peugeot 207 1.4 8v modelo 2014",
    "Motor k4m 2010 Renault Megane Logan Sandero Kangoo",
    "Motor con 04 Toyota Corolla Cross XEI 2.0cvt 2023",
    "Block De ford ranger puma 3.2 con 04 alta",
    "Caja manual de Nissan March 2019",
    "Caja carga Toyota Hilux 2017 Doble Cabina",
]

CARS = [
    "Ford Escape 2.0 Titanium",
    "Escape Ford Titanium 4x4 impecable",
    "BOMBA Gol Trend 2012 full",
    "Bomba!! Peugeot 208 impecable",
    "Turbo Peugeot 208 GT 2021",
    "Peugeot 208 turbo 2021",
    "Motor impecable, Gol Trend",
    "Caja automática Peugeot 208 Allure 2020",
    "Oportunidad Toyota Hilux con defensa y escape deportivo",
    "Toyota Yaris 1.6t Gr 3p",
]


@pytest.mark.parametrize("title", PARTS)
def test_a_part_is_not_a_car(title):
    assert not_vehicle.classify(title) is not None


@pytest.mark.parametrize("title", CARS)
def test_a_car_stays(title):
    assert not_vehicle.classify(title) is None
