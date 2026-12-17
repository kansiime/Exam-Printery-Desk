from django.contrib import admin
from django.urls import include, path, re_path
from rest_framework.routers import DefaultRouter

from accounts import passwords
from accounts import sessions as account_sessions
from printery import daily_sheet, extra_reports
from printery import branch_settings, dashboard, branches, class_sheet, clean, copy_requests, extras, history, manager_report, period_summary, printer_report, receipts, reports, sales_report, series, statement, store_report, term_close, term_printing, weekly
from printery import views as v

router = DefaultRouter()
router.register("branches", branches.BranchViewSet, basename="branch")
router.register("users", v.UserViewSet, basename="user")
router.register("exams", v.ExamViewSet, basename="exam")
router.register("series", series.SeriesViewSet, basename="series")
router.register("prints", v.PrintViewSet, basename="print")
router.register("copy-requests", copy_requests.CopyRequestViewSet, basename="copy-request")
router.register("other-prints", v.OtherPrintViewSet, basename="other-print")
router.register("receipts", v.ReceiptViewSet, basename="receipt")
router.register("issues", v.IssueViewSet, basename="issue")
router.register("returns", v.ReturnViewSet, basename="return")
router.register("schools", v.SchoolViewSet, basename="school")
router.register("visits", v.VisitViewSet, basename="visit")
router.register("payments", v.PaymentViewSet, basename="payment")
router.register("cash", v.CashViewSet, basename="cash")
router.register("handovers", v.HandoverViewSet, basename="handover")
router.register("paper", v.PaperViewSet, basename="paper")
router.register("checks", v.SchoolCheckViewSet, basename="check")
router.register("momo", v.MomoViewSet, basename="momo")
router.register("corrections", v.CorrectionViewSet, basename="correction")
router.register("expenses", reports.ExpenseViewSet, basename="expense")
router.register("feedback", reports.FeedbackViewSet, basename="feedback")

api = [
    path("health/", v.health),
    path("auth/csrf/", v.csrf),
    path("auth/login/", v.login_view),
    path("auth/logout/", v.logout_view),
    path("auth/me/", v.me),
    path("auth/session/", account_sessions.session_status),
    path("auth/session/keep-alive/", account_sessions.keep_alive),
    path("auth/sessions/", account_sessions.my_sessions),
    path("auth/sessions/end-others/", account_sessions.end_other_sessions),
    path("auth/sessions/<int:session_id>/end/", account_sessions.end_my_session),
    path("auth/password/forgot/", passwords.forgot),
    path("auth/password/reset/", passwords.reset),
    path("auth/password/change/", passwords.change),
    path("auth/password/requests/", passwords.reset_requests),
    path("auth/password/requests/<int:request_id>/dismiss/", passwords.dismiss_request),
    path("users/<int:user_id>/reset-code/", passwords.give_code),
    path("notifications/", v.notifications),
    path("notifications/read/", v.notifications_read),
    path("day-close/", extras.day_close),
    path("day-close/<int:close_id>/confirm/", extras.confirm_close),
    path("exams/<int:exam_id>/close/", extras.close_exam),
    path("exams/<int:exam_id>/qr-codes/", extras.qr_codes),
    path("verify/<int:exam_id>/<int:serial>/<str:sig>/", extras.verify_copy),  # stickers printed before random codes
    path("verify/c/<str:code>/<int:serial>/<str:sig>/", extras.verify_code),
    path("push/key/", extras.push_key),
    path("push/subscribe/", extras.push_subscribe),
    path("push/unsubscribe/", extras.push_unsubscribe),
    path("reports/", reports.report),
    path("reports/excel/", reports.report_excel),
    path("reports/debts/", extra_reports.debts_report),
    path("reports/stock/", extra_reports.stock_report),
    path("reports/schools/", extra_reports.schools_report),
    path("reports/invoices/", extra_reports.invoices_report),
    path("reports/my-copies/", extra_reports.my_copies_report),
    path("reports/given-out/", extra_reports.given_out_report),
    path("reports/waiting-print/", extra_reports.waiting_print_report),
    path("reports/cash/", extra_reports.cash_report),
    path("reports/checks/", extra_reports.checks_report),
    path("reports/daily/", daily_sheet.daily_sheet),
    path("series-excel/", series.all_series_excel),
    path("series/<int:series_id>/close/", term_close.close_series),
    path("leftover-counts/", term_close.leftover_counts),
    path("class-sheet/", class_sheet.class_sheet),
    path("class-sheet/excel/", class_sheet.class_sheet_excel),
    path("printed/", term_printing.printing_report),
    path("printed/excel/", term_printing.printing_excel),
    path("term-dates/", term_printing.term_dates_view),
    path("sales-report/", sales_report.sales_report_file),
    path("store-report/", store_report.store_report_file),
    path("period-summary/", period_summary.period_summary_view),
    path("printer-report/", printer_report.printer_report_file),
    path("print-rules/", branch_settings.print_rules),
    path("my-dashboard/", dashboard.my_dashboard),
    path("manager-report/", manager_report.manager_report_file),
    path("settings/", branch_settings.branch_settings),
    path("start-fresh/", clean.start_fresh),
    path("copiers/", branch_settings.copier_list),
    path("weekly-reports/", weekly.weekly_reports),
    path("weekly-reports/send-now/", weekly.weekly_send_now),
    path("weekly-reports/<int:report_id>/file/", weekly.weekly_report_file),
    path("schools/<int:school_id>/statement/", statement.school_statement),
    path("schools/<int:school_id>/statement/excel/", statement.school_statement_excel),
    path("pilot/compare/", reports.pilot_compare),
    path("history/", history.history),
    path("receipts/<str:kind>/<int:obj_id>/", receipts.receipt_info),
    path("r/<str:kind>/<int:obj_id>/<str:code>/", receipts.receipt_pdf),
    path("cancel/", v.cancel_record),
    path("cancelled/", v.cancelled_records),
    path("counts/", v.stock_counts),
    path("summary/overview/", v.overview),
    path("summary/audit/", v.audit_view),
    path("smart/", v.smart_view),
    path("smart/dismiss/", v.SmartDismiss.as_view()),
    path("summary/store/", v.store_summary),
    path("summary/field/", v.field_summary),
    path("summary/debts/", v.debts),
    path("debt-notes/", v.add_debt_note),
    path("summary/cash/", v.cash_summary),
    path("webhooks/momo/", v.momo_webhook),
    path("webhooks/sms/", v.sms_inbound),
    path("", include(router.urls)),
]

def backend_home(request):
    from django.http import HttpResponse
    return HttpResponse(
        "<!doctype html><title>Exam Printery Desk backend</title>"
        "<body style='font-family:system-ui;max-width:560px;margin:60px auto;padding:0 16px;line-height:1.5'>"
        "<h1>This is the backend</h1><p>It stores the data and is working. Your team does not use this address.</p>"
        "<p>Open the <b>frontend</b> (phone app) address to sign in. The owner can also use <a href='/admin/'>/admin/</a>.</p></body>")


urlpatterns = [
    path("", backend_home),
    path("admin/", admin.site.urls),
    path("api/", include(api)),
    # Meter and delivery-note photos: only signed-in staff can open them.
    re_path(r"^media/(?P<path>.+)$", v.protected_media),
]
