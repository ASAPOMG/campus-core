def load_models() -> None:
    from app.admin import models as admin_models  # noqa: F401
    from app.auth import models as auth_models  # noqa: F401
    from app.evaluation import participation_models  # noqa: F401
    from app.evaluation import institutional_models  # noqa: F401
    from app.evaluation import campaign_audit  # noqa: F401
    from app.evaluation import subject_comment_models  # noqa: F401
