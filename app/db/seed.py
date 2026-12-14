"""Carga de datos realistas de demostración cubriendo todos los estados de póliza."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from app.db.database import db_session, init_db, reset_db_tables


def _iso_day(offset_days: int) -> str:
    return (date.today() + timedelta(days=offset_days)).isoformat()


def _iso_ts(offset_days: int) -> str:
    dt = datetime.now(timezone.utc) + timedelta(days=offset_days)
    return dt.replace(microsecond=0).isoformat()


def seed_db(db_path: str | Path, force: bool = False) -> None:
    """Puebla la base de datos con 4 sistemas, 5 clientes y sus pólizas/bitácoras."""
    if force:
        reset_db_tables(db_path)
    else:
        init_db(db_path)

    with db_session(db_path) as conn:
        existing = conn.execute("SELECT COUNT(*) AS c FROM clientes").fetchone()["c"]
        if existing > 0 and not force:
            return

        # 1. Sistemas
        sistemas = [
            ("CONTPAQi Nóminas", "17.2.1"),
            ("CONTPAQi Comercial Premium", "10.1.0"),
            ("CONTPAQi Contabilidad", "17.1.3"),
            ("ERP Inventarios Pro", "4.8.2"),
        ]
        conn.executemany(
            "INSERT INTO sistemas (nombre, version_actual) VALUES (?, ?)",
            sistemas,
        )
        sys_rows = {
            r["nombre"]: r["id"]
            for r in conn.execute("SELECT id, nombre FROM sistemas").fetchall()
        }

        # 2. Clientes
        clientes_data = [
            (
                "Distribuidora Industrial del Norte S.A.",
                "DIN980412AB1",
                "Laura Méndez",
                "lmendez@dinorte.mx",
                1,
            ),
            (
                "Constructora Horizonte del Bajío",
                "CHB050921KL4",
                "Ing. Roberto Salgado",
                "rsalgado@horizontebajio.mx",
                1,
            ),
            (
                "Logística y Fletes del Pacífico",
                "LFP110308MN9",
                "Patricia Guzmán",
                "pguzman@fletespacifico.mx",
                1,
            ),
            (
                "Comercializadora Maya del Sureste",
                "CMS150719PQ2",
                "Carlos Pech",
                "cpech@mayasureste.mx",
                1,
            ),
            (
                "Clínica Dental Reforma",
                "CDR191102RT7",
                "Dra. Sofía Villalobos",
                "svillalobos@dentalreforma.mx",
                1,
            ),
        ]
        conn.executemany(
            "INSERT INTO clientes (nombre, rfc, contacto, email, activo) VALUES (?, ?, ?, ?, ?)",
            clientes_data,
        )
        cli_rows = {
            r["nombre"]: r["id"]
            for r in conn.execute("SELECT id, nombre FROM clientes").fetchall()
        }

        # 3. Pólizas (fechas relativas a hoy para que siempre sea reproducible)
        polizas_data = [
            # Saludable: 20h contratadas, 8.5h confirmadas, 1.5h pendientes -> 11.5h contable, 10.0h proyectado
            (
                cli_rows["Distribuidora Industrial del Norte S.A."],
                "Póliza Empresarial 20h",
                20.0,
                _iso_day(-120),
                _iso_day(245),
                1,
            ),
            # Riesgo de agotamiento: 10h contratadas, 7.5h confirmadas, 3.5h pendientes (2.0 + 1.5) -> +2.5h contable, -1.0h proyectado
            (
                cli_rows["Constructora Horizonte del Bajío"],
                "Póliza PyME 10h",
                10.0,
                _iso_day(-90),
                _iso_day(180),
                1,
            ),
            # Adeudo: 15h contratadas, 16.5h confirmadas -> -1.5h contable
            (
                cli_rows["Logística y Fletes del Pacífico"],
                "Póliza Soporte 15h",
                15.0,
                _iso_day(-200),
                _iso_day(90),
                1,
            ),
            # Saldo bajo / por vencer: 12h contratadas, 9.0h confirmadas, vence en 10 días -> +3.0h pero vence pronto
            (
                cli_rows["Comercializadora Maya del Sureste"],
                "Póliza Anual 12h",
                12.0,
                _iso_day(-355),
                _iso_day(10),
                1,
            ),
            # Saludable: 10h contratadas, 2.0h confirmadas, 1.0h pendiente -> 8.0h contable, 7.0h proyectado
            (
                cli_rows["Clínica Dental Reforma"],
                "Póliza Básica 10h",
                10.0,
                _iso_day(-30),
                _iso_day(335),
                1,
            ),
        ]
        conn.executemany(
            """
            INSERT INTO polizas (cliente_id, nombre_plan, horas_contratadas, fecha_inicio, fecha_vencimiento, activa)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            polizas_data,
        )
        pol_rows = {
            r["cliente_id"]: r["id"]
            for r in conn.execute("SELECT id, cliente_id FROM polizas WHERE activa = 1").fetchall()
        }

        # 4. Servicios pendientes (incluye un servicio remoto en curso para demostrar el flag determinista)
        servicios_data = [
            (
                cli_rows["Distribuidora Industrial del Norte S.A."],
                sys_rows["CONTPAQi Comercial Premium"],
                "Miguel Torres",
                "Configuración de nueva serie de facturación para sucursal Monterrey y validación de plantilla PDF.",
                1.5,
                "PENDIENTE",
                _iso_day(-2),
            ),
            (
                cli_rows["Constructora Horizonte del Bajío"],
                sys_rows["CONTPAQi Nóminas"],
                "Ana Morales",
                "Revisión de cálculo de PTU y ajuste de conceptos exentos para cuadrilla de obra.",
                2.0,
                "PENDIENTE",
                _iso_day(-3),
            ),
            (
                cli_rows["Constructora Horizonte del Bajío"],
                sys_rows["CONTPAQi Contabilidad"],
                "Miguel Torres",
                "Cierre contable mensual y conciliación de pólizas de egresos con XML recibidos.",
                1.5,
                "EN_CURSO_REMOTO",
                _iso_day(0),
            ),
            (
                cli_rows["Clínica Dental Reforma"],
                sys_rows["ERP Inventarios Pro"],
                "Luis Herrera",
                "Alta de almacén de insumos dentales y ajuste de permisos para recepcionista.",
                1.0,
                "PENDIENTE",
                _iso_day(-1),
            ),
        ]
        conn.executemany(
            """
            INSERT INTO servicios_pendientes
                (cliente_id, sistema_id, asesor_asignado, descripcion_problema, horas_estimadas, estado, fecha_creacion)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            servicios_data,
        )

        # 5. Bitácoras confirmadas (las sumas cuadran exacto con las horas consumidas esperadas)
        bitacoras_seed = [
            # Distribuidora Industrial del Norte: 3.5 + 3.0 + 2.0 = 8.5h
            (
                "Distribuidora Industrial del Norte S.A.",
                "CONTPAQi Comercial Premium",
                "Miguel Torres",
                _iso_day(-25),
                3.5,
                "Actualización a CFDI 4.0 y renovación de CSD",
                "Error 301 al timbrar facturas tras cambio de domicilio fiscal.",
                "El certificado de sello digital (CSD) cargado correspondía a la vigencia anterior y el código postal del emisor no coincidía con la constancia SAT.",
                "Se cargó el nuevo CSD vigente, se actualizó el código postal en datos de empresa y se validó el timbrado de prueba en CFDI 4.0.",
                "Se actualizó el CSD y el código postal para corregir el error 301 de timbrado CFDI 4.0.",
            ),
            (
                "Distribuidora Industrial del Norte S.A.",
                "CONTPAQi Contabilidad",
                "Ana Morales",
                _iso_day(-14),
                3.0,
                "Respaldo y reconstrucción de índices SQL Server",
                "Lentitud extrema al generar balanza de comprobación del ejercicio actual.",
                "Fragmentación superior al 75% en índices de movimientos contables y archivo de log sin truncar.",
                "Se ejecutó respaldo completo, reconstrucción de índices en SQL Server y depuración controlada del log de transacciones.",
                "Mantenimiento a base SQL Server por lentitud en balanza.",
            ),
            (
                "Distribuidora Industrial del Norte S.A.",
                "CONTPAQi Nóminas",
                "Luis Herrera",
                _iso_day(-5),
                2.0,
                "Actualización de tablas ISR 2026 y subsidio al empleo",
                "Diferencias de retención en primera quincena del mes.",
                "Las tablas de ISR vigentes no habían sido importadas tras la última actualización menor del sistema.",
                "Se actualizaron las tablas de ISR y subsidio al empleo, recalculando la prenómina de 42 empleados sin diferencias.",
                "Se cargaron tablas de ISR nuevas y se recalculó prenómina.",
            ),
            # Constructora Horizonte del Bajío: 2.5 + 3.0 + 2.0 = 7.5h
            (
                "Constructora Horizonte del Bajío",
                "CONTPAQi Nóminas",
                "Ana Morales",
                _iso_day(-20),
                2.5,
                "Timbrado de nómina semanal con error en CURP de reingreso",
                "El PAC rechazaba 4 recibos con error NOM157 por datos del receptor.",
                "Los empleados de obra tenían espacios finales en la CURP y régimen fiscal desactualizado.",
                "Se depuraron espacios en catálogo de empleados, se validaron constancias fiscales y se reintentó timbrado exitoso.",
                "Se corrigió error NOM157 en CURP de 4 empleados de obra.",
            ),
            (
                "Constructora Horizonte del Bajío",
                "CONTPAQi Contabilidad",
                "Miguel Torres",
                _iso_day(-11),
                3.0,
                "Configuración de descarga masiva de XML y asociación a pólizas",
                "El módulo de descarga directa del SAT arrojaba error de FIEL inválida.",
                "La e.firma había vencido la semana previa y la ruta de almacenamiento en red carecía de permisos de escritura.",
                "Se integró la nueva e.firma, se otorgaron permisos al recurso compartido y se descargaron 340 XML pendientes.",
                "Renovación de FIEL en descarga masiva de XML y permisos de carpeta.",
            ),
            (
                "Constructora Horizonte del Bajío",
                "ERP Inventarios Pro",
                "Luis Herrera",
                _iso_day(-4),
                2.0,
                "Ajuste de existencias y costeo promedio en almacén de obra",
                "Diferencia negativa en salidas de cemento por captura desfasada.",
                "Movimientos de entrada registrados con fecha posterior a las salidas generaban capa de costo en cero.",
                "Se reordenaron las fechas de entrada previa autorización contable y se ejecutó utilería de recosteo.",
                "Recosteo de inventario de obra por entradas desfasadas.",
            ),
            # Logística y Fletes del Pacífico: 6.0 + 5.5 + 5.0 = 16.5h (adeudo -1.5h)
            (
                "Logística y Fletes del Pacífico",
                "CONTPAQi Comercial Premium",
                "Miguel Torres",
                _iso_day(-40),
                6.0,
                "Implementación de complemento Carta Porte 3.1",
                "Bloqueo en facturación de traslados por campos obligatorios de mercancía y operador.",
                "Faltaban claves de permiso SCT, configuración vehicular y RFC de figura de transporte en catálogo.",
                "Se configuraron catálogos de autotransporte, operadores y rutas, logrando timbrado válido con Carta Porte 3.1.",
                "Configuración completa de Carta Porte 3.1 para rutas del Pacífico.",
            ),
            (
                "Logística y Fletes del Pacífico",
                "CONTPAQi Contabilidad",
                "Ana Morales",
                _iso_day(-18),
                5.5,
                "Migración de servidor SQL y ajuste de conexiones en 8 terminales",
                "Error de conexión TCP/IP 10061 al abrir estaciones de trabajo tras cambio de servidor.",
                "SQL Server Browser detenido y regla de puerto 1433 bloqueada en firewall de Windows.",
                "Se habilitó SQL Browser, se abrió puerto TCP 1433 en red privada y se actualizaron archivos de conexión en las 8 terminales.",
                "Migración de SQL Server y apertura de puertos para 8 terminales.",
            ),
            (
                "Logística y Fletes del Pacífico",
                "CONTPAQi Comercial Premium",
                "Luis Herrera",
                _iso_day(-6),
                5.0,
                "Recuperación de base de datos dañada por corte eléctrico",
                "Estado SUSPECT en base de datos comercial al arrancar el servidor.",
                "Corte eléctrico sin respaldo de UPS corrompió páginas del archivo de transacciones.",
                "Se puso la base en modo EMERGENCY, se ejecutó DBCC CHECKDB con reparación verificada y se restauró operación sin pérdida de folios.",
                "Reparación de base en estado SUSPECT tras apagón.",
            ),
            # Comercializadora Maya del Sureste: 4.5 + 4.5 = 9.0h
            (
                "Comercializadora Maya del Sureste",
                "ERP Inventarios Pro",
                "Luis Herrera",
                _iso_day(-30),
                4.5,
                "Sincronización de lectores de código de barras y etiquetas",
                "Lectura duplicada de códigos EAN-13 en recepción de mercancía.",
                "Configuración de sufijo Enter + Tab en pistola USB provocaba doble envío en formulario.",
                "Se reprogramó el escáner mediante hoja de códigos para enviar solo sufijo CR y se probaron 50 lecturas continuas.",
                "Reconfiguración de escáneres USB por lectura duplicada.",
            ),
            (
                "Comercializadora Maya del Sureste",
                "CONTPAQi Comercial Premium",
                "Miguel Torres",
                _iso_day(-9),
                4.5,
                "Corrección de complemento de pagos REP 2.0",
                "Error CRP20214 al timbrar complemento de recepción de pagos en parcialidades.",
                "El importe de saldo insoluto no coincidía con la suma de impuestos trasladados proporcionales.",
                "Se ajustó el cálculo de redondeo en factura origen y se emitió correctamente el REP 2.0.",
                "Solución a rechazo CRP20214 en complemento de pagos.",
            ),
            # Clínica Dental Reforma: 2.0h
            (
                "Clínica Dental Reforma",
                "CONTPAQi Comercial Premium",
                "Ana Morales",
                _iso_day(-12),
                2.0,
                "Configuración de factura global diaria a público en general",
                "Dudas sobre periodicidad y clave de producto en factura global semanal.",
                "No estaba parametrizada la regla de periodicidad '02 - Semanal' ni la clave SAT 01010101.",
                "Se dejó configurada la plantilla de factura global semanal con retención cero y validación de timbrado.",
                "Configuración de factura global semanal para la clínica.",
            ),
        ]

        for (
            cliente_nombre,
            sistema_nombre,
            asesor,
            fecha_servicio,
            duracion,
            titulo,
            problema,
            diagnostico,
            solucion,
            texto_original,
        ) in bitacoras_seed:
            cid = cli_rows[cliente_nombre]
            pid = pol_rows[cid]
            sid = sys_rows[sistema_nombre]
            ts = _iso_ts(-1)
            conn.execute(
                """
                INSERT INTO bitacoras (
                    cliente_id, poliza_id, sistema_id, servicio_pendiente_id,
                    asesor, fecha_servicio, duracion_horas, titulo,
                    problema_reportado, diagnostico, solucion_aplicada,
                    texto_original, estado, created_at, confirmed_at
                )
                VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, 'CONFIRMADA', ?, ?)
                """,
                (
                    cid,
                    pid,
                    sid,
                    asesor,
                    fecha_servicio,
                    duracion,
                    titulo,
                    problema,
                    diagnostico,
                    solucion,
                    texto_original,
                    ts,
                    ts,
                ),
            )

        conn.commit()
