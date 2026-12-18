from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient
from accounts.services import issue_tokens

from companies.models import Company

from .models import InsightComment, InsightPost


class CommunityTests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.author = users.create_user(username="author")
        self.reader = users.create_user(username="reader")
        self.company = Company.objects.create(corp_code="00000001", name="테스트 기업")
        self.posts = "/api/radar/posts/"
        self.author_client = self.member(self.author)
        self.reader_client = self.member(self.reader)

    def member(self, user):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {issue_tokens(user)[0]}")
        return client

    def create_post(self, company_id=None):
        response = self.author_client.post(
            self.posts, {"title": " 제목 ", "body": "본문", "company_id": company_id},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        return f"{self.posts}{response.data['id']}/"

    def create_comment(self, post):
        response = self.reader_client.post(f"{post}comments/", {"body": "댓글"}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        return f"/api/radar/comments/{response.data['id']}/"

    def test_post_crud_permissions_validation_and_pagination(self):
        anonymous = APIClient()
        self.assertEqual(anonymous.post(self.posts, {}, format="json").status_code, 401)
        self.assertEqual(self.author_client.post(
            self.posts, {"title": "제목", "body": "본문", "author_id": self.reader.pk}, format="json",
        ).status_code, 400)
        url = self.create_post(self.company.pk)
        self.create_post()
        response = anonymous.get(self.posts, {"q": "본문", "page_size": 1})
        self.assertEqual(response.data["count"], 2)
        self.assertIsNotNone(response.data["next"])
        result = anonymous.get(self.posts, {"company_id": self.company.pk}).data["results"][0]
        self.assertEqual(result["title"], "제목")
        self.assertEqual(result["company_name"], self.company.name)
        self.assertNotIn("author", result)
        self.assertFalse(result["is_mine"])
        self.assertTrue(self.author_client.get(url).data["is_mine"])
        self.assertFalse(self.reader_client.get(url).data["is_mine"])
        self.assertEqual(anonymous.get(self.posts, {"page": 999}).status_code, 400)
        self.assertEqual(self.reader_client.patch(url, {"body": "수정"}, format="json").status_code, 403)
        self.assertEqual(self.reader_client.delete(url).status_code, 403)
        self.assertEqual(self.author_client.patch(url, {}, format="json").status_code, 400)
        result = self.author_client.patch(url, {"title": "수정", "company_id": None}, format="json")
        self.assertEqual(result.data["title"], "수정")
        self.assertIsNone(result.data["company_id"])
        self.assertEqual(self.author_client.delete(url).status_code, 204)
        self.assertEqual(anonymous.get(url).status_code, 404)
        self.assertTrue(InsightPost.objects.filter(title="수정", is_active=False).exists())

    def test_post_search_can_target_title_or_body(self):
        self.create_post()
        client = APIClient()
        for field, keyword, expected in [
            ("title", "제목", 1),
            ("title", "본문", 0),
            ("body", "본문", 1),
            ("body", "제목", 0),
        ]:
            with self.subTest(field=field, keyword=keyword):
                response = client.get(self.posts, {"q": keyword, "search_by": field})
                self.assertEqual(response.data["count"], expected)
        self.assertEqual(client.get(self.posts, {"search_by": "invalid"}).status_code, 400)

    def test_mine_filter_only_returns_own_active_posts(self):
        mine_url = self.create_post()
        removed_url = self.create_post()
        self.author_client.delete(removed_url)
        self.reader_client.post(self.posts, {"title": "다른 글", "body": "본문"}, format="json")
        params = {"mine": "true", "q": "본문", "search_by": "body", "page_size": 1}
        self.assertEqual(APIClient().get(self.posts, params).status_code, 401)
        result = self.author_client.get(self.posts, params).data
        self.assertEqual(result["count"], 1)
        self.assertEqual(str(result["results"][0]["id"]), mine_url.strip("/").split("/")[-1])
        self.assertTrue(result["results"][0]["is_mine"])

    def test_post_views_count_detail_reads_only(self):
        url = self.create_post()
        client = APIClient()
        self.assertEqual(client.get(self.posts).data["results"][0]["view_count"], 0)
        self.assertEqual(client.get(url).data["view_count"], 1)
        updated = self.author_client.patch(url, {"title": "새 제목"}, format="json")
        self.assertEqual(updated.data["view_count"], 1)
        self.assertEqual(client.get(url).data["view_count"], 2)
        self.assertEqual(client.get(self.posts).data["results"][0]["view_count"], 2)

    def test_comment_crud_and_hidden_parent(self):
        post = self.create_post()
        comment = self.create_comment(post)
        response = APIClient().get(f"{post}comments/").data
        self.assertEqual(APIClient().get(self.posts).data["results"][0]["comment_count"], 1)
        self.assertEqual(response["count"], 1)
        self.assertNotIn("author", response["results"][0])
        self.assertFalse(response["results"][0]["is_mine"])
        self.assertTrue(self.reader_client.get(comment).data["is_mine"])
        self.assertEqual(self.author_client.patch(comment, {"body": "수정"}, format="json").status_code, 403)
        self.assertEqual(self.reader_client.patch(comment, {"body": "수정"}, format="json").data["body"], "수정")
        self.assertEqual(self.reader_client.delete(comment).status_code, 204)
        self.assertEqual(APIClient().get(self.posts).data["results"][0]["comment_count"], 0)
        self.assertTrue(InsightComment.objects.filter(body="수정", is_active=False).exists())
        other_comment = self.create_comment(post)
        self.assertEqual(self.author_client.delete(post).status_code, 204)
        for url in [f"{post}comments/", other_comment]:
            self.assertEqual(APIClient().get(url).status_code, 404)
        self.assertEqual(self.reader_client.put(f"{other_comment}like/").status_code, 404)

    def test_likes_are_independent_and_idempotent_per_user(self):
        post = self.create_post()
        comment = self.create_comment(post)
        for entry in [post, comment]:
            url = f"{entry}like/"
            self.assertEqual(APIClient().put(url).status_code, 401)
            for _ in range(2):
                self.assertEqual(self.author_client.put(url).data, {"liked": True, "like_count": 1})
            self.assertEqual(self.reader_client.put(url).data, {"liked": True, "like_count": 2})
            self.assertTrue(self.reader_client.get(entry).data["liked"])
            self.assertFalse(APIClient().get(entry).data["liked"])
            for _ in range(2):
                self.assertEqual(self.author_client.delete(url).data, {"liked": False, "like_count": 1})
            self.assertEqual(self.reader_client.get(entry).data["like_count"], 1)
