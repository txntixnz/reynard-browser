#import "EmptyFieldPaste.h"
#import <objc/runtime.h>

// Implemented by the release engine's ChildView (GeckoEditableSupport.mm).
@protocol RYNEditor <UITextInput>
- (BOOL)isEditable;
- (CGRect)_selectionClipRect;
@end

// Before iOS 17 Gecko only asks for selection commands when there is a
// selection. An empty field cannot create one. Observe a second tap or hold
// without stealing the original click, suppressing scrolling or moving focus.
API_AVAILABLE(ios(16.0))
@interface RYNEmptyFieldPaste : NSObject <UIGestureRecognizerDelegate, UIEditMenuInteractionDelegate>
@property(nonatomic, weak) UIView<RYNEditor> *editor;
@property(nonatomic, strong) UIEditMenuInteraction *menu;
@property(nonatomic) CGPoint anchor;
@end

@implementation RYNEmptyFieldPaste
- (BOOL)canOfferAt:(CGPoint)point {
    UIView<RYNEditor> *view = self.editor;
    if (!view.window.isKeyWindow || !view.isFirstResponder || !view.isEditable ||
        !CGRectContainsPoint(view.bounds, point) || view.hasText || view.markedTextRange) {
        return NO;
    }
    UITextRange *selection = view.selectedTextRange;
    if (!selection.isEmpty) return NO;

    CGRect field = [view _selectionClipRect];
    // Gecko returns its entire bounds if editor geometry is missing. In
    // that case only a tap next to the caret is safe to interpret.
    if (CGRectEqualToRect(field, view.bounds) || CGRectIsEmpty(field)) {
        CGRect caret = [view caretRectForPosition:selection.start];
        if (CGRectIsEmpty(caret)) return NO;
        field = CGRectInset(caret, -22, -12);
    }
    return CGRectContainsPoint(field, point) &&
           [view canPerformAction:@selector(paste:) withSender:nil];
}

- (BOOL)gestureRecognizer:(UIGestureRecognizer *)gesture shouldReceiveTouch:(UITouch *)touch {
    return touch.type == UITouchTypeDirect && [self canOfferAt:[touch locationInView:self.editor]];
}

- (BOOL)gestureRecognizer:(UIGestureRecognizer *)gesture
    shouldRecognizeSimultaneouslyWithGestureRecognizer:(UIGestureRecognizer *)other {
    return YES;
}

- (void)inspectGesture:(UIGestureRecognizer *)gesture {
    if (gesture.state != UIGestureRecognizerStateEnded) return;
    CGPoint point = [gesture locationInView:self.editor];
    dispatch_async(dispatch_get_main_queue(), ^{
        if (![self canOfferAt:point]) return;
        self.anchor = point;
        [self.menu presentEditMenuWithConfiguration:
            [UIEditMenuConfiguration configurationWithIdentifier:nil sourcePoint:point]];
    });
}

- (UIMenu *)editMenuInteraction:(UIEditMenuInteraction *)interaction
          menuForConfiguration:(UIEditMenuConfiguration *)configuration
              suggestedActions:(NSArray<UIMenuElement *> *)suggestions {
    if (![self canOfferAt:self.anchor]) return [UIMenu menuWithChildren:@[]];
    // Prefer UIKit's localized command. If the empty selection produced no
    // command, route an explicit user tap through Gecko's normal paste path.
    for (UIMenuElement *item in suggestions) {
        if ([item isKindOfClass:UICommand.class] && ((UICommand *)item).action == @selector(paste:)) {
            return [UIMenu menuWithChildren:@[item]];
        }
    }
    __weak RYNEmptyFieldPaste *weakSelf = self;
    CGPoint point = self.anchor;
    UIAction *paste = [UIAction actionWithTitle:NSLocalizedString(@"Paste", @"Paste clipboard into empty field")
        image:[UIImage systemImageNamed:@"doc.on.clipboard"] identifier:nil handler:^(UIAction *action) {
            RYNEmptyFieldPaste *owner = weakSelf;
            if ([owner canOfferAt:point]) [owner.editor paste:action];
        }];
    return [UIMenu menuWithChildren:@[paste]];
}
@end

void GeckoInstallEmptyFieldPaste(UIView *view) {
    if (@available(iOS 17.0, *)) return;
    if (@available(iOS 16.0, *)) {
        static char key;
        if (objc_getAssociatedObject(view, &key) ||
            ![view respondsToSelector:@selector(isEditable)] ||
            ![view respondsToSelector:@selector(_selectionClipRect)] ||
            ![view conformsToProtocol:@protocol(UITextInput)]) return;
        RYNEmptyFieldPaste *owner = [RYNEmptyFieldPaste new];
        owner.editor = (UIView<RYNEditor> *)view;
        objc_setAssociatedObject(view, &key, owner, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
        owner.menu = [[UIEditMenuInteraction alloc] initWithDelegate:owner];
        [view addInteraction:owner.menu];
        UITapGestureRecognizer *tap = [[UITapGestureRecognizer alloc]
            initWithTarget:owner action:@selector(inspectGesture:)];
        UILongPressGestureRecognizer *hold = [[UILongPressGestureRecognizer alloc]
            initWithTarget:owner action:@selector(inspectGesture:)];
        for (UIGestureRecognizer *gesture in @[tap, hold]) {
            gesture.delegate = owner;
            gesture.cancelsTouchesInView = NO;
            gesture.delaysTouchesBegan = NO;
            gesture.delaysTouchesEnded = NO;
            [view addGestureRecognizer:gesture];
        }
    }
}
