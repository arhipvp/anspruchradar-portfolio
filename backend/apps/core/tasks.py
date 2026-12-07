from celery import shared_task


@shared_task(bind=True, ignore_result=False)
def smoke_ping(self):
    return self.request.id
