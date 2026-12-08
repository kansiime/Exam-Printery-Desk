"""Branches, for the super admin: create them, close or reopen them, and compare how each is doing."""
from django.db import transaction
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from accounts.models import Branch, User

from .branching import adopt_orphans, use_branch
from .permissions import AdminOnly
from .services import Ledger, audit


class BranchSerializer(serializers.ModelSerializer):
    class Meta:
        model = Branch
        fields = ["id", "name", "location", "phone", "is_active", "created_at"]

    def validate_name(self, name):
        name = name.strip()
        dupes = Branch.objects.filter(name__iexact=name)
        if self.instance:
            dupes = dupes.exclude(pk=self.instance.pk)
        if dupes.exists():
            raise serializers.ValidationError("There is already a branch with this name.")
        return name


def branch_row(b):
    """A branch with its people and headline figures, worked out inside that branch."""
    people = list(User.objects.filter(branch=b, is_superuser=False).exclude(role=User.Role.OWNER))
    active = [u for u in people if u.is_active]
    with use_branch(b.id):
        L = Ledger()
        k = L.overview()["kpis"]
        findings = audit(L)["findings"]
    return {**BranchSerializer(b).data,
            "managers": [{"id": u.id, "name": u.display_name} for u in active if u.role == User.Role.MANAGER],
            "staff": {r: sum(1 for u in active if u.role == r) for r in ("manager", "printer", "store", "sales")},
            "kpis": k, "serious": sum(1 for f in findings if f["level"] == "bad"),
            "warnings": sum(1 for f in findings if f["level"] == "warn"),
            "exams": len(L.exams)}


class BranchViewSet(mixins.CreateModelMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.UpdateModelMixin,
                    viewsets.GenericViewSet):
    serializer_class = BranchSerializer
    permission_classes = [AdminOnly]
    queryset = Branch.objects.all()
    http_method_names = ["get", "post", "patch"]
    branch_free = True

    def list(self, request, *args, **kwargs):
        return Response([branch_row(b) for b in self.get_queryset()])

    @transaction.atomic
    def perform_create(self, serializer):
        first = not Branch.objects.exists()
        b = serializer.save(created_by=self.request.user)
        if first:
            adopt_orphans(b)  # everything recorded before branches existed belongs to the first branch

    @action(detail=True, methods=["get"])
    def summary(self, request, pk=None):
        return Response(branch_row(self.get_object()))
