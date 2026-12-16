def post_worker_init(worker):
    # Start scheduled services on idle WSGI instances, after a potential preload/fork.
    for name in ("cyclades_start", "akto_start", "opco_start", "admission_commission_start", "bts_brochures_start", "student_push_start"):
        start = getattr(worker.wsgi, "extensions", {}).get(name)
        if start:
            start()
