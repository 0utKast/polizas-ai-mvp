"""Tests unitarios de lógica determinista de pólizas, saldos y bitácoras."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.db.database import db_session
from app.db.seed import seed_db
from app.models.schemas import BitacoraDraftIn, BitacoraPatchIn
from app.services.bitacoras import (
    actualizar_borrador_bitacora,
    confirmar_bitacora,
    crear_borrador_bitacora,
    descartar_bitacora,
)
from app.services.polizas import (
    buscar_clientes,
    listar_alertas_polizas,
    obtener_estado_poliza,
)


@pytest.fixture()
def seeded_db(tmp_path: Path) -> Path:
    db_file = tmp_path / "test_polizas.db"
    seed_db(db_file, force=True)
    return db_file


def test_calculo_saldos_y_semaforos_iniciales(seeded_db: Path) -> None:
    with db_session(seeded_db) as conn:
        # 1. Constructora Horizonte: 10h contratadas, 7.5h consumidas, 3.5h comprometidas
        horizonte = buscar_clientes(conn, "Horizonte")
        assert len(horizonte) == 1
        est_h = obtener_estado_poliza(conn, horizonte[0]["id"])
        assert est_h["horas_contratadas"] == 10.0
        assert est_h["horas_consumidas"] == 7.5
        assert est_h["horas_comprometidas"] == 3.5
        assert est_h["saldo_contable"] == 2.5
        assert est_h["saldo_proyectado"] == -1.0
        assert est_h["semaforo"] == "RIESGO_AGOTAMIENTO"
        assert est_h["tiene_servicio_remoto_activo"] is True

        # 2. Logística y Fletes del Pacífico: adeudo real (-1.5h)
        pacifico = buscar_clientes(conn, "Pacifico")
        assert len(pacifico) == 1
        est_p = obtener_estado_poliza(conn, pacifico[0]["id"])
        assert est_p["saldo_contable"] == -1.5
        assert est_p["semaforo"] == "ADEUDO"

        # 3. Alertas ordenadas por prioridad
        alertas = listar_alertas_polizas(conn)
        nombres_alerta = [a["cliente_nombre"] for a in alertas]
        assert "Logística y Fletes del Pacífico" in nombres_alerta
        assert "Constructora Horizonte del Bajío" in nombres_alerta
        assert "Comercializadora Maya del Sureste" in nombres_alerta


def test_flujo_borrador_edicion_y_confirmacion_atomica(seeded_db: Path) -> None:
    with db_session(seeded_db) as conn:
        horizonte = buscar_clientes(conn, "Horizonte")[0]
        est_antes = obtener_estado_poliza(conn, horizonte["id"])
        pendiente_nominas = [
            sp for sp in est_antes["servicios_pendientes"] if sp["sistema_nombre"] == "CONTPAQi Nóminas"
        ][0]

        # Crear borrador asociando el servicio pendiente de 2.0h
        borrador = crear_borrador_bitacora(
            conn,
            BitacoraDraftIn(
                cliente_id=horizonte["id"],
                sistema_nombre="Nóminas",
                servicio_pendiente_id=pendiente_nominas["id"],
                asesor="Ana Morales",
                duracion_horas=2.0,
                titulo="Ajuste de cálculo PTU y conceptos exentos",
                problema_reportado="Error en timbrado de PTU para cuadrilla.",
                diagnostico="Topes exentos desactualizados en concepto.",
                solucion_aplicada="Se ajustó fórmula de exento y se validó cálculo.",
                texto_original="Terminé el pendiente de PTU de Horizonte, fueron 2 horas.",
            ),
        )
        assert borrador["estado"] == "BORRADOR"
        assert borrador["impacto_poliza"]["saldo_contable_antes"] == 2.5
        assert borrador["impacto_poliza"]["saldo_contable_despues"] == 0.5
        # Al cerrar el pendiente de 2.0h, libera esas 2.0h comprometidas: no cuenta doble
        assert borrador["impacto_poliza"]["cierra_servicio_pendiente"] is True
        assert borrador["impacto_poliza"]["saldo_proyectado_despues"] == -1.0

        # Mientras siga en BORRADOR, el saldo real NO cambia
        est_durante = obtener_estado_poliza(conn, horizonte["id"])
        assert est_durante["saldo_contable"] == 2.5

        # Editar borrador a 2.5h
        editado = actualizar_borrador_bitacora(
            conn,
            borrador["id"],
            BitacoraPatchIn(duracion_horas=2.5),
        )
        assert editado["duracion_horas"] == 2.5
        assert editado["impacto_poliza"]["saldo_contable_despues"] == 0.0

        # Confirmar en 1 clic
        res = confirmar_bitacora(conn, borrador["id"])
        assert res["bitacora"]["estado"] == "CONFIRMADA"
        assert res["estado_poliza"]["saldo_contable"] == 0.0
        # Solo queda pendiente el servicio de Contabilidad (1.5h)
        assert res["estado_poliza"]["horas_comprometidas"] == 1.5
        assert res["estado_poliza"]["saldo_proyectado"] == -1.5

        # Doble confirmación debe fallar
        with pytest.raises(RuntimeError):
            confirmar_bitacora(conn, borrador["id"])


def test_descartar_borrador_no_afecta_poliza(seeded_db: Path) -> None:
    with db_session(seeded_db) as conn:
        clinica = buscar_clientes(conn, "Dental")[0]
        borrador = crear_borrador_bitacora(
            conn,
            BitacoraDraftIn(
                cliente_id=clinica["id"],
                sistema_nombre="ERP Inventarios Pro",
                asesor="Luis Herrera",
                duracion_horas=1.0,
                titulo="Prueba de descarte",
                problema_reportado="Alta de almacén.",
                diagnostico="Falta catálogo.",
                solucion_aplicada="Configuración inicial.",
                texto_original="1h en clínica dental",
            ),
        )
        descartado = descartar_bitacora(conn, borrador["id"])
        assert descartado["estado"] == "DESCARTADA"

        est = obtener_estado_poliza(conn, clinica["id"])
        assert est["horas_consumidas"] == 2.0
        assert est["saldo_contable"] == 8.0


def test_normalizacion_fecha_servicio_cuando_llm_envia_none_string(seeded_db: Path) -> None:
    with db_session(seeded_db) as conn:
        clinica = buscar_clientes(conn, "Dental")[0]
        borrador = crear_borrador_bitacora(
            conn,
            BitacoraDraftIn(
                cliente_id=clinica["id"],
                sistema_nombre="ERP Inventarios Pro",
                asesor="Luis Herrera",
                fecha_servicio="None",
                duracion_horas=0.5,
                titulo="Revisión rápida de almacén",
                problema_reportado="Consulta de permisos.",
                diagnostico="Perfil restringido.",
                solucion_aplicada="Se asignó perfil de lectura.",
                texto_original="Media hora en clínica dental",
            ),
        )
        assert len(borrador["fecha_servicio"]) == 10
        assert borrador["fecha_servicio"].count("-") == 2

