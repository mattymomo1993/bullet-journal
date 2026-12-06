from django.shortcuts import render, reverse, HttpResponseRedirect, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import View

from .models import Assignments, ReflectionPost
from .forms import AddAssignment, AddReflection
# Create your views here.


class JournalPageView(LoginRequiredMixin, View):
    def get(self, request):
        kenzie_assignments = Assignments.objects.filter(user_created=request.user)
        assignments_count = kenzie_assignments.all().count()
        reflection_posts = ReflectionPost.objects.filter(
            reflection_user_created=request.user).order_by('-submission_time')
        return render(request, "journal_profile.html", {'assignments': kenzie_assignments, 'reflection': reflection_posts, 'count': assignments_count})


class AddAssignmentView(LoginRequiredMixin, View):
    def get(self, request):
        form = AddAssignment()
        return render(request, 'forms/generic_form.html', {'form': form})

    def post(self, request):
        if request.method == 'POST':
                form = AddAssignment(request.POST)
                if form.is_valid():
                    data = form.cleaned_data
                    Assignments.objects.create(
                        title=data['title'],
                        description=data['description'],
                        assignment_type='New',
                        user_created=request.user,
                    )
        return HttpResponseRedirect(reverse('journal'))


class AddReflectionView(LoginRequiredMixin, View):
    def get(self, request):
        form = AddReflection()
        return render(request, 'forms/generic_form.html', {'form': form})

    def post(self, request):
        if request.method == 'POST':
            form = AddReflection(request.POST)
            if form.is_valid():
                data = form.cleaned_data
                ReflectionPost.objects.create(
                    title=data['title'],
                    content=data['content'],
                    name_post=data['name_post'],
                    reflection_user_created=request.user,
                )
        return HttpResponseRedirect(reverse('journal'))


def get_own_assignment(request, assignment_id):
    """Fetch an assignment owned by the current user, or 404."""
    return get_object_or_404(Assignments, id=assignment_id, user_created=request.user)


class AssignmentDetailView(LoginRequiredMixin, View):
    def get(self, request, assignment_id):
        assignment = get_own_assignment(request, assignment_id)
        return render(request, 'assignment_detail.html', {
            'assignment': assignment,
            'types': [t for t, _ in Assignments.TYPE],
        })


class SetAssignmentTypeView(LoginRequiredMixin, View):
    """Change an assignment's type. The subclasses below fix which type."""
    assignment_type = None

    def get(self, request, assignment_id):
        assignment = get_own_assignment(request, assignment_id)
        assignment.assignment_type = self.assignment_type
        assignment.save()
        return redirect('assignment_detail', assignment_id=assignment_id)


class NewAssignmentView(SetAssignmentTypeView):
    assignment_type = 'New'


class LessonAssignmentView(SetAssignmentTypeView):
    assignment_type = 'Lesson'


class ActivityAssignmentView(SetAssignmentTypeView):
    assignment_type = 'Activity'


class QuizAssignmentView(SetAssignmentTypeView):
    assignment_type = 'Quiz'


class AssessmentAssignmentView(SetAssignmentTypeView):
    assignment_type = 'Assessment'


class CompletedAssignmentView(SetAssignmentTypeView):
    assignment_type = 'Completed'


class DeleteAssignmentView(LoginRequiredMixin, View):
    def get(self, request, assignment_id):
        get_own_assignment(request, assignment_id).delete()
        return HttpResponseRedirect(reverse('journal'))


class DeleteReflectionView(LoginRequiredMixin, View):
    def post(self, request, reflection_id):
        try:
            reflection = ReflectionPost.objects.get(id=reflection_id, reflection_user_created=request.user)
            reflection.delete()
        except ReflectionPost.DoesNotExist:
            pass
        return HttpResponseRedirect(reverse('journal'))