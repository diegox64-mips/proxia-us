from __future__ import unicode_literals

from django.db import models
from django.db.models import signals
from django.core.cache import cache

from clients.models import User

def after_save_blog(sender, instance, **kwargs):
    cache.delete('blog.list')
    cache.delete(f"blog.post.{instance.pk}")

def after_save_category(sender, instance, **kwargs):
    cache.delete('blog.categories')

class Category(models.Model):
    name = models.CharField(max_length=255)
    created_date = models.DateTimeField(auto_now_add=True)
    modified_date = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name

    @classmethod
    def get_blog_categories(cls):
        categories = cache.get("blog.categories")
        if not categories:
            categories = cls.objects.all()
        cache.set("blog.categories", categories, timeout=None)      
        return categories  

    class Meta:
        verbose_name = 'Categoria'
        verbose_name_plural = 'Categorias'
        ordering = ['-created_date']
        indexes = [
            models.Index(fields=['id'])
        ]

signals.post_save.connect(after_save_category, sender=Category)

class Post(models.Model):
    title = models.CharField(max_length=255)
    thumb = models.CharField(max_length=255, null=True, blank=True)
    content = models.TextField(null=True, blank=True)
    youtube = models.CharField(max_length=255, null=True, blank=True)
    user = models.ForeignKey(User, null=True, blank=True, on_delete=models.CASCADE)
    category = models.ForeignKey(Category, on_delete=models.CASCADE)
    created_date = models.DateTimeField(auto_now_add=True)
    modified_date = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.title

    class Meta:
        verbose_name = 'Post'
        verbose_name_plural = 'Posts'
        ordering = ['-created_date']
        indexes = [
            models.Index(fields=['id', 'category']),
            models.Index(fields=['category']),
            models.Index(fields=['id']),
        ]
    
    def save(self, *args, **kwargs):
        self.youtube = self.remove_char()
        super(Post, self).save(*args, **kwargs)

    def remove_char(self):
        if self.youtube:
            link = self.youtube.replace('https://www.youtube.com/watch?v=', '').replace('https://youtu.be/', '')
            return link
        return None
    
    @classmethod
    def get_blog_list(cls):
        posts = cache.get("blog.list")
        if not posts:
            posts = cls.objects.all()
        cache.set("blog.list", posts, timeout=None)      
        return posts  
    
    @classmethod
    def get_blog_post(cls, pk):
        post = cache.get(f"blog.post.{pk}")
        if not post:
            post = cls.objects.get(pk=pk)
        cache.set(f"blog.post.{pk}", post, timeout=None)        
        return post

signals.post_save.connect(after_save_blog, sender=Post)